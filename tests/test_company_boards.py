"""Company career pages (Greenhouse, Lever, Ashby) and cross-source merging.

The three platforms are replaced by an httpx MockTransport; no network is used.
"""

import httpx
import pytest

from app.config import get_settings
from app.intelligence.jd.company_boards import Company, find_company, parse_listing
from app.intelligence.jd.live import build_job, infer_seniority, is_tech_title
from app.intelligence.taxonomy import load_taxonomy
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JDRequirements
from app.schemas.jobs import JobSearchRequest
from app.services.company_boards import CompanyBoards
from app.services.live_jobs import (
    JSearchClient,
    LiveJobService,
    MemoryLiveJobStore,
    configure_live_jobs,
    merge_sources,
)

DESCRIPTION = (
    "We are hiring a backend engineer to build Python services with FastAPI and "
    "PostgreSQL. You will design REST APIs, run them on Kubernetes and AWS, and write "
    "tests with pytest. Experience with Kafka and Redis is a plus. 2+ years preferred."
)

ACME = Company(name="Acme", ats="greenhouse", slug="acme", aliases=["acme software pvt ltd"])
BETA = Company(name="Beta", ats="lever", slug="beta")
GAMMA = Company(name="Gamma", ats="ashby", slug="gamma")
DIRECTORY = (ACME, BETA, GAMMA)

GREENHOUSE_LIST = {
    "jobs": [
        {"id": 1, "title": "Backend Engineer", "location": {"name": "Bengaluru, India"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
         "first_published": "2026-12-10T10:00:00-05:00"},
        {"id": 2, "title": "Senior Backend Engineer", "location": {"name": "Pune, India"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/2",
         "first_published": "2026-12-09T10:00:00-05:00"},
        {"id": 3, "title": "Account Manager (Backend Sales)", "location": {"name": "Bengaluru"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/3"},
        {"id": 4, "title": "Backend Engineer", "location": {"name": "San Francisco, CA"},
         "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/4"},
    ]
}  # fmt: skip
LEVER_LIST = [
    {"id": "b1", "text": "Software Engineer - Backend", "workplaceType": "hybrid",
     "categories": {"location": "Bangalore", "allLocations": ["Bangalore"]},
     "hostedUrl": "https://jobs.lever.co/beta/b1", "applyUrl": "https://jobs.lever.co/beta/b1/apply",
     "createdAt": 1765000000000, "descriptionPlain": DESCRIPTION,
     "lists": [{"text": "Requirements", "content": "<li>Python</li><li>Docker</li>"}]},
]  # fmt: skip
ASHBY_LIST = {
    "jobs": [
        {"id": "g1", "title": "Backend Developer", "location": "Remote", "isRemote": True,
         "jobUrl": "https://jobs.ashbyhq.com/gamma/g1", "publishedAt": "2026-12-01T00:00:00Z",
         "descriptionPlain": DESCRIPTION, "isListed": True},
        {"id": "g2", "title": "Hidden Backend Role", "location": "Remote", "isRemote": True,
         "jobUrl": "https://jobs.ashbyhq.com/gamma/g2", "descriptionPlain": DESCRIPTION,
         "isListed": False},
    ]
}  # fmt: skip


class FakeBoards:
    def __init__(self, broken: set[str] | None = None) -> None:
        self.broken = broken or set()
        self.calls: list[str] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            self.calls.append(url)
            if any(slug in url for slug in self.broken):
                return httpx.Response(503)
            if url.endswith("/boards/acme/jobs"):
                return httpx.Response(200, json=GREENHOUSE_LIST)
            if "/boards/acme/jobs/" in url:
                return httpx.Response(
                    200, json={"content": "&lt;p&gt;" + DESCRIPTION + "&lt;/p&gt;"}
                )
            if "lever.co/v0/postings/beta" in url:
                return httpx.Response(200, json=LEVER_LIST)
            if "ashbyhq.com/posting-api/job-board/gamma" in url:
                return httpx.Response(200, json=ASHBY_LIST)
            return httpx.Response(404)

        return httpx.MockTransport(handler)


def boards(fake: FakeBoards) -> CompanyBoards:
    return CompanyBoards(get_settings(), directory=DIRECTORY, transport=fake.transport())


@pytest.fixture(autouse=True)
def _reset_service():
    yield
    configure_live_jobs(LiveJobService(get_settings(), MemoryLiveJobStore()))


def test_each_platform_listing_is_parsed() -> None:
    gh = parse_listing(ACME, GREENHOUSE_LIST)
    assert [p.posting_id for p in gh] == ["1", "2", "3", "4"]
    assert gh[0].description is None  # fetched per posting on demand
    lever = parse_listing(BETA, LEVER_LIST)[0]
    assert lever.title == "Software Engineer - Backend" and "Python" in (lever.description or "")
    assert lever.apply_url == "https://jobs.lever.co/beta/b1/apply"
    ashby = parse_listing(GAMMA, ASHBY_LIST)
    assert [p.posting_id for p in ashby] == ["g1"]  # unlisted roles are skipped
    assert ashby[0].remote


def test_company_names_resolve_exactly_not_fuzzily() -> None:
    assert find_company("Acme Software Pvt. Ltd.", DIRECTORY) is ACME
    assert find_company("ACME", DIRECTORY) is ACME
    assert find_company("Acme Rockets Inc", DIRECTORY) is None
    assert find_company("", DIRECTORY) is None


def test_titles_must_name_a_tech_role_and_levels_set_seniority() -> None:
    assert is_tech_title("Senior Backend Engineer")
    assert not is_tech_title("Area Collection Manager (Frontend)")
    assert not is_tech_title("Account Director - Agentic AI")
    empty = JDRequirements()
    assert infer_seniority("Software Development Engineer 2", empty) is Seniority.MID
    assert infer_seniority("SDE-1", empty) is Seniority.JUNIOR
    assert infer_seniority("Software Engineer III", empty) is Seniority.SENIOR


async def test_search_matches_role_city_and_country_across_platforms() -> None:
    fake = FakeBoards()
    jobs, failed = await boards(fake).search(
        JobSearchRequest(text="python backend developer", location="Bengaluru")
    )
    assert failed == []
    companies = sorted({job.company for job in jobs})
    # Pune and San Francisco are filtered out; the sales role is not a tech role; the
    # remote Ashby role stays (remote is fine for a city search).
    assert companies == ["Acme", "Beta", "Gamma"]
    assert all(job.source == "company" for job in jobs)
    assert all(job.role_family is RoleFamily.BACKEND for job in jobs)
    assert all("python" in job.raw_text.casefold() for job in jobs)
    acme = next(job for job in jobs if job.company == "Acme")
    assert acme.apply_url == "https://job-boards.greenhouse.io/acme/jobs/1"


async def test_listings_are_cached_and_one_broken_board_is_reported() -> None:
    fake = FakeBoards(broken={"beta"})
    service = boards(fake)
    jobs, failed = await service.search(JobSearchRequest(text="backend engineer"))
    assert failed == ["Beta"] and {job.company for job in jobs} == {"Acme", "Gamma"}
    listing_calls = sum(
        "acme/jobs" in url and not url.split("/")[-1].isdigit() for url in fake.calls
    )
    await service.search(JobSearchRequest(text="backend engineer"))
    again = sum("acme/jobs" in url and not url.split("/")[-1].isdigit() for url in fake.calls)
    assert listing_calls == again == 1


async def test_company_profile_counts_skills_across_other_roles() -> None:
    profile = await boards(FakeBoards()).profile(
        ACME, RoleFamily.BACKEND, {"python"}, exclude_title="Backend Engineer"
    )
    assert profile.source == "career_page" and profile.open_roles == 3  # SF is outside India
    assert profile.analyzed_roles == 1  # "Senior Backend Engineer"; the same title is excluded
    python = next(s for s in profile.skills if s.skill_id == "python")
    assert python.you_have and python.share == 1.0
    assert any(not s.you_have for s in profile.skills)


def _job(company: str, title: str, source: str, job_id: str):
    job = build_job(
        job_id=job_id, title=title, company=company, description=DESCRIPTION,
        taxonomy=load_taxonomy(), location="Bengaluru, India", source=source,  # type: ignore[arg-type]
    )  # fmt: skip
    assert job is not None
    return job


def test_merge_prefers_official_postings_and_drops_duplicates() -> None:
    official = [_job("Acme", "Backend Engineer", "company", "live_a")]
    aggregated = [
        _job("Acme Software Pvt Ltd", "Backend Engineer", "live", "live_b"),  # same opening
        _job("Other", "Backend Engineer", "live", "live_c"),
    ]
    merged = merge_sources(official, aggregated, limit=10)
    assert [job.id for job in merged] == ["live_a", "live_c"]


async def test_live_search_merges_sources_and_survives_a_failed_job_api() -> None:
    class DownTransport(httpx.MockTransport):
        def __init__(self) -> None:
            super().__init__(lambda request: httpx.Response(429))

    client = JSearchClient("k", "https://jsearch.example.com", "/search-v2", "in", DownTransport())
    service = LiveJobService(
        get_settings(), MemoryLiveJobStore(), client=client, boards=boards(FakeBoards())
    )
    result = await service.search(JobSearchRequest(text="backend engineer", location="Bengaluru"))
    assert result.source == "live" and result.fallback_reason is None
    assert result.sources == {"company_pages": len(result.jobs)}
    assert result.note and "company career pages only" in result.note
    # Postings found this way can be scored later by ID.
    assert await service.get(result.jobs[0].id) is not None


def test_directory_file_is_valid() -> None:
    from app.intelligence.jd.company_boards import load_directory

    directory = load_directory()
    assert len(directory) >= 20
    assert len({c.slug for c in directory}) == len(directory)
