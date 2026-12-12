"""Copilot agents with scripted models: routing, delegation, approvals, memory, limits."""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.copilot.agents import build_copilot_graph
from app.copilot.errors import CopilotThreadNotFoundError
from app.copilot.runtime import CopilotAwaitingApprovalError, CopilotRuntime
from app.schemas.career import BulletRewriteDraft, BulletRewriteSetDraft
from app.schemas.copilot import (
    ApprovalDecision,
    CopilotChatRequest,
    CopilotResumeRequest,
    CopilotStatus,
)
from app.services import career, workspace
from app.services.memory import UserMemory
from app.services.storage import MemoryWorkspaceStore
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fake_chat import ScriptedChatModel, call, say
from tests.fakes import FakeLLM
from tests.file_factories import make_docx

OWNER = "user_a"


async def _setup(mode: str, scripts: dict[str, list[Any]], owner: str | None = OWNER):
    store = MemoryWorkspaceStore()
    bundle = await workspace.ingest_resume(
        store, "r.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id=owner
    )
    models = {role: ScriptedChatModel(script=steps) for role, steps in scripts.items()}
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[
                    BulletRewriteDraft(
                        ref_id="b1", rewritten="Delivered [X] backend fixes", rationale="r"
                    )
                ]
            )
        }
    )
    graph = build_copilot_graph(
        mode=mode,  # type: ignore[arg-type]
        model_factory=lambda role: models[role],
        checkpointer=InMemorySaver(),
    )
    runtime = CopilotRuntime(
        graph,
        store=store,
        llm=llm,
        memory=UserMemory(InMemoryStore()),
        mode=mode,  # type: ignore[arg-type]
    )
    return runtime, store, bundle.resume.resume_id, models


async def test_single_agent_selects_one_tool_and_reports_artifacts() -> None:
    runtime, _, resume_id, models = await _setup(
        "single",
        {
            "supervisor": [
                call("skill_gap", role_family="backend"),
                say("You cover a quarter of backend requirements."),
            ]
        },
    )
    turn = await runtime.chat(
        CopilotChatRequest(message="What am I missing for backend?", resume_id=resume_id), OWNER
    )
    assert turn.status is CopilotStatus.COMPLETED
    assert [step.tool for step in turn.trace] == ["skill_gap"]
    assert turn.artifacts["skill_gap_id"].startswith("gap_")
    assert turn.message == "You cover a quarter of backend requirements."
    # The tool's JSON result went back to the model.
    tool_result = models["supervisor"].received[1][-1]
    assert "required_coverage_pct" in tool_result.text


async def test_supervisor_delegates_and_specialist_artifacts_bubble_up() -> None:
    runtime, _, resume_id, models = await _setup(
        "multi",
        {
            "supervisor": [
                call("learning_agent", task="Compute the backend skill gap."),
                say("Here is your gap summary."),
            ],
            "learning_agent": [call("skill_gap", role_family="backend"), say("Gap computed.")],
            "resume_agent": [],
            "job_market_agent": [],
            "interview_agent": [],
        },
    )
    turn = await runtime.chat(
        CopilotChatRequest(message="What should I learn next?", resume_id=resume_id), OWNER
    )
    assert turn.status is CopilotStatus.COMPLETED
    assert turn.trace[0].tool == "learning_agent"
    assert turn.trace[0].specialist_steps == ["skill_gap"]
    assert turn.artifacts["skill_gap_id"].startswith("gap_")
    # Unused specialists were never called.
    assert models["resume_agent"].received == []
    # The specialist got only the delegated task, not the whole conversation.
    assert models["learning_agent"].received[0][-1].text == "Compute the backend skill gap."


async def _proposal(runtime: CopilotRuntime, resume_id: str, owner: str | None) -> str:
    proposal = await career.propose_improvements(
        runtime.store, runtime.llm, owner_id=owner, resume_id=resume_id
    )
    return proposal.improvement_id or ""


async def test_applying_improvements_pauses_for_approval_then_applies() -> None:
    runtime, store, resume_id, _ = await _setup("single", {"supervisor": []})
    improvement_id = await _proposal(runtime, resume_id, OWNER)
    runtime.graph  # noqa: B018 - same graph, new script below
    model = ScriptedChatModel(
        script=[call("apply_resume_improvements", improvement_id=improvement_id), say("Applied.")]
    )
    runtime.graph = build_copilot_graph(
        mode="single", model_factory=lambda role: model, checkpointer=InMemorySaver()
    )

    paused = await runtime.chat(
        CopilotChatRequest(message="Apply those rewrites", resume_id=resume_id), OWNER
    )
    assert paused.status is CopilotStatus.AWAITING_APPROVAL
    approval = paused.pending_approvals[0]
    assert approval.tool == "apply_resume_improvements"
    assert approval.args["improvement_id"] == improvement_id
    # The user sees the exact before/after text, read from storage.
    proposal = await career.get_improvement(store, improvement_id, OWNER)
    assert approval.preview is not None
    change = approval.preview.changes[0]
    assert (change.before, change.after) == (
        proposal.rewrites[0].original,
        proposal.rewrites[0].rewritten,
    )
    assert any("placeholder" in note for note in approval.preview.notes)
    history = await runtime.history(paused.thread_id, OWNER)
    assert history.pending_approvals[0].preview == approval.preview
    assert (await store.get_resume(resume_id)).parse_version == 1

    with pytest.raises(CopilotAwaitingApprovalError):
        await runtime.chat(CopilotChatRequest(message="hi", thread_id=paused.thread_id), OWNER)

    done = await runtime.resume(
        paused.thread_id,
        CopilotResumeRequest(
            decisions=[ApprovalDecision(interrupt_id=approval.interrupt_id, decision="approve")]
        ),
        OWNER,
    )
    assert done.status is CopilotStatus.COMPLETED
    assert done.message == "Applied."
    assert (await store.get_resume(resume_id)).parse_version == 2


async def test_rejected_approval_changes_nothing() -> None:
    runtime, store, resume_id, _ = await _setup("single", {"supervisor": []})
    improvement_id = await _proposal(runtime, resume_id, OWNER)
    model = ScriptedChatModel(
        script=[
            call("apply_resume_improvements", improvement_id=improvement_id),
            say("Okay, I left your resume unchanged."),
        ]
    )
    runtime.graph = build_copilot_graph(
        mode="single", model_factory=lambda role: model, checkpointer=InMemorySaver()
    )
    paused = await runtime.chat(
        CopilotChatRequest(message="Apply them", resume_id=resume_id), OWNER
    )
    done = await runtime.resume(
        paused.thread_id,
        CopilotResumeRequest(
            decisions=[
                ApprovalDecision(
                    interrupt_id=paused.pending_approvals[0].interrupt_id,
                    decision="reject",
                    message="Not yet",
                )
            ]
        ),
        OWNER,
    )
    assert done.status is CopilotStatus.COMPLETED
    assert (await store.get_resume(resume_id)).parse_version == 1
    # The model was told the tool did not run.
    assert "Not yet" in model.received[-1][-1].text


async def test_threads_are_isolated_per_owner_and_resume_persists_across_turns() -> None:
    runtime, _, resume_id, models = await _setup(
        "single",
        {"supervisor": [say("Hello!"), call("review_resume"), say("Reviewed.")]},
    )
    first = await runtime.chat(CopilotChatRequest(message="hi", resume_id=resume_id), OWNER)
    # Second turn omits resume_id; the thread remembers it.
    second = await runtime.chat(
        CopilotChatRequest(message="review my resume", thread_id=first.thread_id), OWNER
    )
    assert second.trace[0].tool == "review_resume"
    assert "error" not in models["supervisor"].received[-1][-1].text

    history = await runtime.history(first.thread_id, OWNER)
    assert [m.role for m in history.messages] == ["user", "assistant", "user", "assistant"]
    with pytest.raises(CopilotThreadNotFoundError):
        await runtime.history(first.thread_id, "user_b")


async def test_other_users_resume_is_rejected_up_front() -> None:
    runtime, _, resume_id, _ = await _setup("single", {"supervisor": []})
    with pytest.raises(workspace.ResumeNotFoundError):
        await runtime.chat(CopilotChatRequest(message="hi", resume_id=resume_id), "user_b")


async def test_missing_resume_becomes_an_explainable_tool_error() -> None:
    runtime, _, _, models = await _setup(
        "single",
        {"supervisor": [call("ats_score", role_family="backend"), say("Please upload a resume.")]},
    )
    turn = await runtime.chat(CopilotChatRequest(message="score my resume"), OWNER)
    assert turn.status is CopilotStatus.COMPLETED
    assert "No resume is selected" in models["supervisor"].received[1][-1].text


async def test_preferences_are_saved_and_reach_the_next_prompt() -> None:
    runtime, _, resume_id, models = await _setup(
        "single",
        {
            "supervisor": [
                call("save_preferences", target_role_family="backend", hours_per_week=12),
                say("Saved."),
                say("Noted."),
            ]
        },
    )
    turn = await runtime.chat(
        CopilotChatRequest(message="I want backend roles, 12 hours a week", resume_id=resume_id),
        OWNER,
    )
    assert turn.trace[0].tool == "save_preferences"
    profile = await runtime.memory.get(OWNER)
    assert [f.value for f in profile.target_role_families] == ["backend"]
    assert profile.hours_per_week == 12

    await runtime.chat(CopilotChatRequest(message="thanks"), OWNER)
    system_prompt = models["supervisor"].received[-1][0].text
    assert "Target roles: backend" in system_prompt
    assert "12 h/week" in system_prompt


async def test_anonymous_users_get_no_long_term_memory() -> None:
    runtime, _, resume_id, _ = await _setup(
        "single",
        {"supervisor": [call("save_preferences", target_role_family="backend"), say("ok")]},
        owner=None,
    )
    turn = await runtime.chat(
        CopilotChatRequest(message="remember backend", resume_id=resume_id), None
    )
    assert turn.status is CopilotStatus.COMPLETED
    assert (await runtime.memory.get(None)).is_empty()


async def test_runaway_tool_loops_are_cut_off() -> None:
    model = ScriptedChatModel(
        script=[call("role_insights", role_family="backend")], repeat_last=True
    )
    runtime, _, resume_id, _ = await _setup("single", {"supervisor": []})
    runtime.graph = build_copilot_graph(
        mode="single", model_factory=lambda role: model, checkpointer=InMemorySaver()
    )
    turn = await runtime.chat(
        CopilotChatRequest(message="loop forever", resume_id=resume_id), OWNER
    )
    assert len(model.received) <= 8
    assert turn.status in {CopilotStatus.COMPLETED, CopilotStatus.FAILED}


class _RateLimitedModel(ScriptedChatModel):
    def _generate(self, messages, stop=None, run_manager=None, **kw):  # type: ignore[override]
        from langchain_core.exceptions import ModelRateLimitError

        self.received.append(list(messages))
        raise ModelRateLimitError("429 requests per day quota exceeded")


async def test_rate_limited_primary_falls_back_to_the_secondary_model() -> None:
    primary = _RateLimitedModel()
    fallback = ScriptedChatModel(script=[say("Answered by the fallback model.")])
    runtime, _, _, _ = await _setup("single", {"supervisor": []})
    runtime.graph = build_copilot_graph(
        mode="single",
        model_factory=lambda role: primary,
        fallback_factory=lambda role: fallback,
        checkpointer=InMemorySaver(),
    )
    turn = await runtime.chat(CopilotChatRequest(message="hello"), OWNER)
    assert turn.message == "Answered by the fallback model."
    assert primary.received and fallback.received


async def test_exhausted_quota_is_a_clean_429() -> None:
    from app.copilot.runtime import CopilotRateLimitedError

    runtime, _, _, _ = await _setup("single", {"supervisor": []})
    runtime.graph = build_copilot_graph(
        mode="single", model_factory=lambda role: _RateLimitedModel(), checkpointer=InMemorySaver()
    )
    with pytest.raises(CopilotRateLimitedError):
        await runtime.chat(CopilotChatRequest(message="hello"), OWNER)


async def test_failed_tools_tell_the_model_not_to_improvise() -> None:
    runtime, _, resume_id, models = await _setup(
        "single",
        {
            "supervisor": [
                call("evaluate_interview_answer", session_id="intv_missing", question_id="q1",
                     answer="An index is a B-tree."),
                say("That step failed."),
            ]
        },
    )  # fmt: skip
    await runtime.chat(CopilotChatRequest(message="grade my answer", resume_id=resume_id), OWNER)
    tool_message = models["supervisor"].received[1][-1].text
    assert '"error"' in tool_message
    assert "Do not produce the result yourself" in tool_message


async def test_snapshot_fallback_notice_reaches_the_user_even_if_the_model_omits_it() -> None:
    runtime, _, resume_id, _ = await _setup(
        "multi",
        {
            "supervisor": [
                call("job_market_agent", task="Find remote python backend jobs."),
                say("Here are some jobs."),  # says nothing about the snapshot
            ],
            "job_market_agent": [call("search_jobs", query="python backend"), say("Listed.")],
            "resume_agent": [],
            "learning_agent": [],
            "interview_agent": [],
        },
    )
    turn = await runtime.chat(CopilotChatRequest(message="find jobs", resume_id=resume_id), OWNER)
    assert turn.message == "Here are some jobs."
    assert turn.notices and "saved snapshot" in turn.notices[0]
    assert "notices" not in turn.artifacts


async def test_interview_answers_are_graded_against_the_stored_current_question() -> None:
    from app.schemas.career import (
        AnswerEvaluationDraft,
        Difficulty,
        InterviewQuestionDraft,
        InterviewQuestionSetDraft,
        QuestionCategory,
        RubricScore,
    )
    from app.schemas.common import RoleFamily

    # The model passes only the answer: no session or question IDs to get wrong.
    runtime, store, resume_id, _ = await _setup(
        "single",
        {
            "supervisor": [
                call("evaluate_interview_answer", answer="An index speeds up lookups."),
                say("Graded."),
                call("evaluate_interview_answer", answer="Transactions are atomic units."),
                say("Graded again."),
            ]
        },
    )
    runtime.llm = FakeLLM(
        {
            InterviewQuestionSetDraft: InterviewQuestionSetDraft(
                questions=[
                    InterviewQuestionDraft(
                        question=f"Question {i}?",
                        category=QuestionCategory.DBMS,
                        difficulty=Difficulty.EASY,
                        why_relevant="relevant",
                    )
                    for i in range(2)
                ]
            ),
            AnswerEvaluationDraft: AnswerEvaluationDraft(
                rubric=RubricScore(correctness=4, completeness=4, clarity=4, problem_solving=4)
            ),
        }
    )
    session = await career.start_interview(
        store, runtime.llm, owner_id=OWNER, resume_id=resume_id,
        role_family=RoleFamily.BACKEND, count=2,
    )  # fmt: skip
    first = await runtime.chat(
        CopilotChatRequest(message="An index speeds up lookups.", resume_id=resume_id), OWNER
    )
    await runtime.chat(
        CopilotChatRequest(message="Transactions are atomic units.", thread_id=first.thread_id),
        OWNER,
    )
    stored = await career.get_interview(store, session.session_id, OWNER)
    assert [e.question_id for e in stored.evaluations] == [
        q.question_id for q in session.questions
    ]  # graded in order, each exactly once


async def test_specialist_reports_tool_failures_explicitly() -> None:
    import json

    runtime, _, resume_id, models = await _setup(
        "multi",
        {
            "supervisor": [
                call("interview_agent", task="Grade: indexes speed up reads."),
                say("Interview not started."),
            ],
            "interview_agent": [
                call("evaluate_interview_answer", answer="indexes speed up reads"),
                say("No interview yet."),
            ],
            "resume_agent": [],
            "job_market_agent": [],
            "learning_agent": [],
        },
    )
    await runtime.chat(CopilotChatRequest(message="grade me", resume_id=resume_id), OWNER)
    report = json.loads(models["supervisor"].received[1][-1].text)
    assert report["status"] == "partial"
    assert report["errors"] and "No mock interview" in report["errors"][0]
