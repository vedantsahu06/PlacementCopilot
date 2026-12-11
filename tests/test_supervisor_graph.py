"""Bounded supervisor graph: routing, execution, failures, and human approval."""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graph.corrections import CorrectionDraftError
from app.graph.router import RoutingInput, RuleRouter
from app.graph.runtime import (
    AgentNotAwaitingApprovalError,
    AgentRuntime,
    AgentThreadAwaitingApprovalError,
    AgentThreadNotFoundError,
)
from app.graph.supervisor import build_supervisor_graph
from app.schemas.agent import (
    AgentContactPatch,
    AgentCorrectionDraft,
    AgentIntent,
    AgentResumeRequest,
    AgentRunRequest,
    AgentStatus,
)
from app.schemas.common import RoleFamily
from app.schemas.resume import ResumeParse
from app.services import catalog
from tests.agent_helpers import stored_resume


class FakeDrafter:
    def __init__(self, draft: AgentCorrectionDraft | Exception) -> None:
        self._draft = draft
        self.calls = 0

    async def draft(self, parse: ResumeParse, instruction: str) -> AgentCorrectionDraft:
        self.calls += 1
        if isinstance(self._draft, Exception):
            raise self._draft
        return self._draft


def _runtime(store: Any, drafter: Any = None) -> AgentRuntime:
    graph = build_supervisor_graph(
        store=store,
        router=RuleRouter(),
        drafter=drafter,
        checkpointer=InMemorySaver(),
    )
    return AgentRuntime(graph, checkpoint_backend="memory", router_backend="rules")


# --- rule routing -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("Run an ATS score for backend roles", AgentIntent.ATS_SCORE),
        ("Review my resume please", AgentIntent.REVIEW_RESUME),
        ("Am I a good fit for this job?", AgentIntent.MATCH_JOB),
        ("What skills are in demand for data engineering?", AgentIntent.ROLE_INSIGHTS),
        ("Change my email to a@b.com", AgentIntent.CORRECT_RESUME),
    ],
)
async def test_rule_router_classifies_common_requests(message: str, intent: AgentIntent) -> None:
    jd_id = catalog.corpus_entries()[0].id
    plan = await RuleRouter().route(
        RoutingInput(message=message, resume_id="res_0123456789", jd_id=jd_id)
    )
    assert plan.intent is intent


async def test_rule_router_asks_for_a_resume_before_resume_work() -> None:
    plan = await RuleRouter().route(RoutingInput(message="Review my resume"))
    assert plan.intent is AgentIntent.CLARIFY
    assert plan.clarification is not None and "resume" in plan.clarification.lower()


async def test_rule_router_asks_for_a_role_before_ats_scoring() -> None:
    plan = await RuleRouter().route(
        RoutingInput(message="give me my ats score", resume_id="res_0123456789")
    )
    assert plan.intent is AgentIntent.CLARIFY
    assert "role family" in (plan.clarification or "")


async def test_rule_router_does_not_confuse_words_containing_ai() -> None:
    plan = await RuleRouter().route(RoutingInput(message="explain the market for email roles"))
    assert plan.role_family is None


# --- normal execution ----------------------------------------------------------------


async def test_ats_run_persists_a_report_and_records_the_artifact() -> None:
    store, bundle = await stored_resume()
    runtime = _runtime(store)

    response = await runtime.start(
        AgentRunRequest(
            message="Run an ATS score for backend roles",
            resume_id=bundle.resume.resume_id,
        )
    )

    assert response.status is AgentStatus.COMPLETED
    assert response.intent is AgentIntent.ATS_SCORE
    report_id = response.artifacts.ats_report_id
    assert report_id is not None and report_id.startswith("ats_")
    assert await store.get_ats(report_id) is not None
    assert response.message.startswith("ATS score")


async def test_role_insights_needs_no_resume() -> None:
    store, _ = await stored_resume()
    response = await _runtime(store).start(
        AgentRunRequest(message="What skills are in demand?", role_family=RoleFamily.BACKEND)
    )
    assert response.status is AgentStatus.COMPLETED
    assert response.intent is AgentIntent.ROLE_INSIGHTS
    assert response.results[0].data["jobs"]


async def test_unknown_resume_fails_gracefully() -> None:
    store, _ = await stored_resume()
    response = await _runtime(store).start(
        AgentRunRequest(message="Review my resume", resume_id="res_doesnotexist")
    )
    assert response.status is AgentStatus.FAILED
    assert response.errors == ["Resume not found."]


async def test_clarify_skips_tool_execution() -> None:
    store, bundle = await stored_resume()
    response = await _runtime(store).start(
        AgentRunRequest(message="hello there", resume_id=bundle.resume.resume_id)
    )
    assert response.status is AgentStatus.COMPLETED
    assert response.intent is AgentIntent.CLARIFY
    assert response.results == []


# --- human in the loop ---------------------------------------------------------------


async def test_corrections_pause_then_apply_after_approval() -> None:
    store, bundle = await stored_resume()
    drafter = FakeDrafter(
        AgentCorrectionDraft(
            contact=AgentContactPatch(email="arjun.new@example.com"),
            add_skill_ids=["kubernetes"],
        )
    )
    runtime = _runtime(store, drafter)
    resume_id = bundle.resume.resume_id

    paused = await runtime.start(
        AgentRunRequest(message="Change my email to arjun.new@example.com", resume_id=resume_id)
    )
    assert paused.status is AgentStatus.AWAITING_APPROVAL
    assert paused.interrupt is not None
    assert paused.interrupt.diff["contact"]["email"]["to"] == "arjun.new@example.com"
    # Nothing is saved before approval.
    assert (await store.get_resume(resume_id)).parse_version == 1  # type: ignore[union-attr]

    with pytest.raises(AgentThreadAwaitingApprovalError):
        await runtime.start(AgentRunRequest(message="review my resume", thread_id=paused.thread_id))

    done = await runtime.resume(paused.thread_id, AgentResumeRequest(approved=True))
    assert done.status is AgentStatus.COMPLETED
    assert done.artifacts.resume_parse_version == 2
    updated = await store.get_resume(resume_id)
    assert updated is not None
    assert updated.parse.contact.email == "arjun.new@example.com"
    assert "kubernetes" in {skill.skill_id for skill in updated.parse.skills}
    # The draft step ran once; resuming did not repeat it.
    assert drafter.calls == 1


async def test_rejected_corrections_change_nothing() -> None:
    store, bundle = await stored_resume()
    runtime = _runtime(
        store, FakeDrafter(AgentCorrectionDraft(summary="Backend engineer focused on APIs."))
    )
    paused = await runtime.start(
        AgentRunRequest(message="rewrite my summary", resume_id=bundle.resume.resume_id)
    )
    assert paused.status is AgentStatus.AWAITING_APPROVAL

    done = await runtime.resume(paused.thread_id, AgentResumeRequest(approved=False))
    assert done.status is AgentStatus.COMPLETED
    assert "No changes were applied" in done.message
    assert (await store.get_resume(bundle.resume.resume_id)).parse_version == 1  # type: ignore[union-attr]


async def test_draft_with_no_changes_completes_without_interrupt() -> None:
    store, bundle = await stored_resume()
    current_email = bundle.parse.contact.email
    runtime = _runtime(
        store,
        FakeDrafter(AgentCorrectionDraft(contact=AgentContactPatch(email=current_email))),
    )
    response = await runtime.start(
        AgentRunRequest(message="update my email", resume_id=bundle.resume.resume_id)
    )
    assert response.status is AgentStatus.COMPLETED
    assert response.interrupt is None


async def test_drafter_failure_is_reported_not_raised() -> None:
    store, bundle = await stored_resume()
    runtime = _runtime(store, FakeDrafter(CorrectionDraftError("model unavailable")))
    response = await runtime.start(
        AgentRunRequest(message="update my email", resume_id=bundle.resume.resume_id)
    )
    assert response.status is AgentStatus.FAILED
    assert "model unavailable" in response.errors[0]


async def test_resume_errors_for_unknown_and_idle_threads() -> None:
    store, bundle = await stored_resume()
    runtime = _runtime(store)
    with pytest.raises(AgentThreadNotFoundError):
        await runtime.resume("thread_missing", AgentResumeRequest(approved=True))

    done = await runtime.start(
        AgentRunRequest(message="Review my resume", resume_id=bundle.resume.resume_id)
    )
    with pytest.raises(AgentNotAwaitingApprovalError):
        await runtime.resume(done.thread_id, AgentResumeRequest(approved=True))


async def test_threads_are_isolated() -> None:
    store, bundle = await stored_resume()
    runtime = _runtime(store)
    first = await runtime.start(
        AgentRunRequest(message="Review my resume", resume_id=bundle.resume.resume_id)
    )
    second = await runtime.start(
        AgentRunRequest(message="What skills are in demand?", role_family=RoleFamily.FRONTEND)
    )
    assert first.thread_id != second.thread_id
    first_again = await runtime.get(first.thread_id)
    assert first_again is not None
    assert first_again.intent is AgentIntent.REVIEW_RESUME
    assert first_again.resume_id == bundle.resume.resume_id


async def test_intent_patterns_respect_word_starts() -> None:
    router = RuleRouter()
    stats = await router.route(
        RoutingInput(message="show me hiring stats for backend", resume_id="res_0123456789")
    )
    assert stats.intent is AgentIntent.ROLE_INSIGHTS
    matching = await router.route(
        RoutingInput(
            message="how well am I matching this posting",
            resume_id="res_0123456789",
            jd_id=catalog.corpus_entries()[0].id,
        )
    )
    assert matching.intent is AgentIntent.MATCH_JOB
