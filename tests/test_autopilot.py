"""Career agents run: profile inference, step streaming, failure isolation, HTTP stream."""

import json

from fastapi.testclient import TestClient

from app.intelligence.generation.llm import GenerationRateLimitedError
from app.main import app
from app.schemas.autopilot import AgentRunRequest, AgentRunResult, AgentStep
from app.schemas.career import InterviewQuestionSetDraft, RoadmapDraft
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jobs import JobFitReviewDraft
from app.services.autopilot import infer_profile, run_career_agents
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT, stored_resume
from tests.fakes import FakeLLM
from tests.file_factories import make_docx


async def _run(llm, request_extra=None):
    store, bundle = await stored_resume()
    request = AgentRunRequest(resume_id=bundle.resume.resume_id, **(request_extra or {}))
    events = [e async for e in run_career_agents(store, llm, request, None)]
    steps = [e for e in events if isinstance(e, AgentStep)]
    result = events[-1]
    assert isinstance(result, AgentRunResult)
    return steps, result


def _final(steps: list[AgentStep]) -> dict[str, str]:
    """The last status reported for each step."""
    return {s.step: s.status for s in steps}


async def test_profile_is_inferred_from_the_resume_without_an_llm() -> None:
    _, bundle = await stored_resume()
    profile = infer_profile(bundle.parse, AgentRunRequest(resume_id="r"))
    assert profile.role_family is RoleFamily.BACKEND
    assert profile.seniority is Seniority.JUNIOR
    assert profile.query == "python backend developer"
    assert profile.reasons


async def test_user_choices_override_inference() -> None:
    _, bundle = await stored_resume()
    profile = infer_profile(
        bundle.parse,
        AgentRunRequest(
            resume_id="r", role_family=RoleFamily.DATA_SCIENCE, seniority=Seniority.MID,
            location="Pune", query="ml analyst",
        ),
    )  # fmt: skip
    assert (profile.role_family, profile.seniority) == (RoleFamily.DATA_SCIENCE, Seniority.MID)
    assert (profile.location, profile.query) == ("Pune", "ml analyst")


async def test_every_agent_runs_and_one_failure_does_not_hide_the_rest() -> None:
    llm = FakeLLM(
        {
            JobFitReviewDraft: JobFitReviewDraft(fit_summary="Solid backend fit."),
            RoadmapDraft: RoadmapDraft(summary="Plan", items=[]),
            InterviewQuestionSetDraft: GenerationRateLimitedError("quota"),
        }
    )
    steps, result = await _run(llm, {"fit_count": 2})

    agents = {s.agent for s in steps}
    assert agents == {
        "resume_agent", "job_market_agent", "ats_agent", "learning_agent", "interview_agent"
    }  # fmt: skip
    assert _final(steps) == {
        "profile": "done", "search": "done", "ats": "done", "review": "done",
        "gap": "done", "roadmap": "done", "interview": "error",
    }  # fmt: skip
    # Snapshot results are labelled as such, never passed off as live.
    assert result.search and result.search.source == "corpus"
    assert result.search.fallback_reason
    assert len(result.fits) == 2 and all(f.review for f in result.fits)
    scores = [f.match.total_score for f in result.fits]
    assert scores == sorted(scores, reverse=True)
    assert result.skill_gap and result.roadmap and result.interview is None
    assert "interview" in result.errors


async def test_without_gemini_the_rule_based_steps_still_run() -> None:
    steps, result = await _run(None)
    final = _final(steps)
    assert final["ats"] == final["gap"] == "done"
    assert final["review"] == final["roadmap"] == final["interview"] == "skipped"
    assert result.fits and all(f.review is None for f in result.fits)
    assert result.errors == {}


def test_http_stream_is_ndjson_and_rejects_unknown_resumes() -> None:
    with TestClient(app) as client:
        assert client.post("/api/autopilot/runs", json={"resume_id": "res_nope"}).status_code == 404
        resume_id = client.post(
            "/api/resumes", files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)}
        ).json()["resume"]["resume_id"]
        response = client.post("/api/autopilot/runs", json={"resume_id": resume_id})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[0] == {**events[0], "type": "step", "step": "profile", "status": "running"}
    assert events[-1]["type"] == "result" and events[-1]["fits"]
