"""Live job search: normalization, provider errors, fallback, caching, and scoring.

The JSearch API is replaced by an httpx MockTransport; no network is used.
"""

from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.intelligence.generation.job_fit import check_review
from app.intelligence.jd.live import (
    extract_results,
    family_from_skills,
    family_from_title,
    infer_seniority,
    normalize_posting,
)
from app.intelligence.taxonomy import load_taxonomy
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JDRequirements
from app.schemas.jobs import (
    JobFitReviewDraft,
    JobSearchRequest,
    MissingRequirement,
    SemanticMatch,
)
from app.services import career, workspace
from app.services.live_jobs import (
    JSearchClient,
    LiveJobService,
    MemoryLiveJobStore,
    configure_live_jobs,
)
from tests.agent_helpers import RESUME_TEXT, stored_resume
from tests.fakes import FakeLLM

BACKEND_DESCRIPTION = (
    "We are hiring a backend engineer to build Python services. "
    "Requirements: 1+ years of experience with Python, FastAPI or Django, PostgreSQL, "
    "Docker and REST API design. Experience with Kubernetes and AWS is a plus. "
    "You will design APIs, write tests with pytest, and own deployments to the cloud. "
    "Nice to have: Kafka, Redis caching, and GraphQL."
)


def posting(job_id: str = "abc", title: str = "Backend Engineer", **extra: Any) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "job_title": title,
        "employer_name": "Example Labs",
        "job_publisher": "LinkedIn",
        "job_apply_link": f"https://jobs.example.com/{job_id}",
        "job_description": BACKEND_DESCRIPTION,
        "job_city": "Bengaluru",
        "job_country": "IN",
        "job_is_remote": False,
        "job_posted_at_datetime_utc": "2026-12-01T00:00:00.000Z",
        "job_highlights": {"Qualifications": ["B.Tech in Computer Science"]},
        **extra,
    }


class FakeJSearch:
    def __init__(self, jobs: list[dict[str, Any]] | None = None, status: int = 200) -> None:
        self.jobs = jobs if jobs is not None else []
        self.status = status
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status, json={"status": "OK", "data": self.jobs})

        return httpx.MockTransport(handler)


def service(fake: FakeJSearch | None) -> LiveJobService:
    client = (
        JSearchClient(
            "test-key", "https://jsearch.example.com", "/search-v2", "in", fake.transport()
        )
        if fake
        else None
    )
    svc = LiveJobService(get_settings(), MemoryLiveJobStore(), client)
    configure_live_jobs(svc)
    return svc


@pytest.fixture(autouse=True)
def _reset_service():
    yield
    configure_live_jobs(LiveJobService(get_settings(), MemoryLiveJobStore()))


# --- normalization ---------------------------------------------------------------------


def test_postings_are_normalized_with_deterministic_skills() -> None:
    job = normalize_posting(posting(), load_taxonomy())
    assert job is not None
    assert job.id.startswith("live_") and job.source == "live"
    assert job.role_family is RoleFamily.BACKEND
    assert job.seniority is Seniority.JUNIOR  # "1+ years"
    assert {"python", "fastapi", "postgresql", "docker"} <= set(job.requirements.required_skills)
    assert "kafka" in job.requirements.preferred_skills
    assert job.location == "Bengaluru, IN" and job.apply_url.endswith("/abc")


def test_unusable_postings_are_dropped_not_guessed() -> None:
    taxonomy = load_taxonomy()
    assert normalize_posting(posting(job_description="Apply now!"), taxonomy) is None
    assert normalize_posting(posting(job_apply_link=None), taxonomy) is None
    no_skills = "We need a motivated person to join our sales team. " * 10
    assert normalize_posting(posting(job_description=no_skills), taxonomy) is None
    # Generic title and no hint or profile: family cannot be determined.
    assert normalize_posting(posting(title="Associate"), taxonomy) is None


def test_family_and_seniority_inference() -> None:
    assert family_from_title("Senior Android Developer") is RoleFamily.MOBILE
    assert family_from_title("SDET II") is RoleFamily.QA_AUTOMATION
    assert family_from_title("Software Engineer") is None
    profiles = {
        RoleFamily.BACKEND: {"python", "django", "postgresql"},
        RoleFamily.FRONTEND: {"react"},
    }
    assert family_from_skills(["python", "postgresql", "react"], profiles) is RoleFamily.BACKEND
    assert family_from_skills(["react"], profiles) is None  # below minimum overlap
    reqs = JDRequirements(min_years_experience=6)
    assert infer_seniority("Software Engineer", reqs) is Seniority.SENIOR
    assert infer_seniority("Graduate Engineer Trainee", reqs) is Seniority.JUNIOR


def test_both_response_envelopes_are_understood() -> None:
    assert extract_results({"data": [{"job_id": 1}]}) == [{"job_id": 1}]
    assert extract_results({"data": {"jobs": [{"job_id": 2}], "cursor": "x"}}) == [{"job_id": 2}]
    assert extract_results({"error": "nope"}) == []


# --- search, cache, fallback -----------------------------------------------------------


async def test_live_search_sends_key_as_header_and_caches_results() -> None:
    fake = FakeJSearch([posting("a"), posting("b", title="Python Developer")])
    svc = service(fake)
    request = JobSearchRequest(text="backend developer", location="Pune", limit=5)

    first = await svc.search(request)
    assert first.source == "live" and not first.cached and len(first.jobs) == 2
    sent = fake.requests[0]
    assert sent.headers["X-RapidAPI-Key"] == "test-key"
    assert sent.url.params["query"] == "backend developer in Pune"
    assert sent.url.params["country"] == "in"
    assert "test-key" not in str(sent.url)

    second = await svc.search(request)
    assert second.cached and len(fake.requests) == 1  # no second API call


@pytest.mark.parametrize(
    ("status", "reason"), [(429, "quota"), (403, "rejected"), (500, "HTTP 500")]
)
async def test_provider_errors_fall_back_to_the_labelled_snapshot(status: int, reason: str) -> None:
    svc = service(FakeJSearch(status=status))
    result = await svc.search(
        JobSearchRequest(text="python backend", role_family=RoleFamily.BACKEND)
    )
    assert result.source == "corpus"
    assert result.fallback_reason and reason in result.fallback_reason
    assert "saved snapshot" in result.fallback_reason
    assert result.jobs and all(job.source == "corpus" for job in result.jobs)


async def test_without_a_key_search_uses_the_snapshot() -> None:
    result = await service(None).search(JobSearchRequest(text="react frontend"))
    assert result.source == "corpus" and "not configured" in (result.fallback_reason or "")


# --- scoring against live postings --------------------------------------------------


async def test_ats_match_and_skill_gap_run_against_live_postings() -> None:
    svc = service(FakeJSearch([posting(str(i), employer_name=f"Example {i}") for i in range(4)]))
    store, bundle = await stored_resume()
    resume_id = bundle.resume.resume_id
    found = await svc.search(JobSearchRequest(text="backend engineer"))
    jd_id = found.jobs[0].id

    ats = await workspace.run_ats(store, resume_id, RoleFamily.FRONTEND, owner_id=None, jd_id=jd_id)
    assert ats.target_jd_ids == [jd_id]
    assert ats.target_role_family is RoleFamily.BACKEND  # the posting's family wins
    match = await workspace.run_match(store, resume_id, jd_id, owner_id=None)
    assert match.target_jd_id == jd_id

    gap = await career.run_skill_gap(
        store, resume_id, owner_id=None, role_family=RoleFamily.BACKEND
    )
    assert gap.target_jd_ids and all(jd.startswith("live_") for jd in gap.target_jd_ids)


async def test_job_fit_combines_rules_with_a_checked_review() -> None:
    svc = service(FakeJSearch([posting("fit")]))
    store, bundle = await stored_resume()
    jd_id = (await svc.search(JobSearchRequest(text="backend engineer"))).jobs[0].id
    llm = FakeLLM(
        {
            JobFitReviewDraft: JobFitReviewDraft(
                fit_summary="Good backend fit.",
                semantic_matches=[
                    SemanticMatch(
                        requirement="write tests with pytest",
                        resume_evidence="Wrote pytest coverage for critical payment flows",
                    ),
                    SemanticMatch(  # fabricated evidence: must be dropped
                        requirement="Kafka",
                        resume_evidence="Ran Kafka clusters at scale for 3 years",
                    ),
                ],
                missing_requirements=[
                    MissingRequirement(requirement="GraphQL"),
                    MissingRequirement(requirement="Mainframe COBOL"),  # not in posting
                ],
                advice=["Mention REST API design explicitly."],
                keywords_to_add_if_true=["GraphQL", "Blockchain"],
            )
        }
    )
    report = await career.job_fit(
        store, llm, owner_id=None, resume_id=bundle.resume.resume_id, jd_id=jd_id
    )
    assert report.ats.total_score > 0 and report.match.total_score > 0
    review = report.review
    assert review is not None
    assert [m.requirement for m in review.semantic_matches] == ["write tests with pytest"]
    assert [m.requirement for m in review.missing_requirements] == ["GraphQL"]
    assert review.keywords_to_add_if_true == ["GraphQL"]
    assert review.dropped_items == 3
    assert "RESUME" not in llm.calls[0][1]  # resume goes in the user turn, tagged
    assert "<resume>" in llm.calls[0][2] and "<job_posting>" in llm.calls[0][2]

    saved = await career.get_job_fit(store, report.fit_id or "", None)
    assert saved.review == review


async def test_job_fit_without_llm_still_returns_scores() -> None:
    svc = service(FakeJSearch([posting("nolm")]))
    store, bundle = await stored_resume()
    jd_id = (await svc.search(JobSearchRequest(text="backend engineer"))).jobs[0].id
    report = await career.job_fit(
        store, None, owner_id=None, resume_id=bundle.resume.resume_id, jd_id=jd_id
    )
    assert report.review is None and "not configured" in (report.review_unavailable_reason or "")


def test_review_checks_quote_the_resume() -> None:
    draft = JobFitReviewDraft(
        semantic_matches=[
            SemanticMatch(requirement="caching", resume_evidence="Redis caching and query indexes")
        ]
    )
    kept = check_review(draft, RESUME_TEXT, "Experience with caching layers")
    assert len(kept.semantic_matches) == 1
    rejected = check_review(draft, "Unrelated resume text", "Experience with caching layers")
    assert rejected.semantic_matches == [] and rejected.dropped_items == 1
