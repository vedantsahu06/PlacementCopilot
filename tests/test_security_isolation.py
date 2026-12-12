"""Cross-user isolation regression tests.

Background: the retired Phase-2 ``/api/agent/runs`` endpoint checked ownership only for
``payload.resume_id`` while its router also pulled ``res_…`` IDs out of the message
text, and its tools read and wrote resumes without an owner check. User B could read,
score, and (with Gemini) rewrite user A's resume by pasting A's resume ID into a chat
message. Ownership is now enforced in ``app.services.workspace`` and
``app.services.career`` for every read and write, and the copilot's tools take the
owner and resume only from the trusted runtime context.

These tests cover the API, the service layer, and the agent/tool layer.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.copilot.agents import build_copilot_graph
from app.copilot.errors import CopilotThreadNotFoundError
from app.copilot.runtime import CopilotRuntime
from app.copilot.tools import (
    ACTION_TOOLS,
    INTERVIEW_TOOLS,
    LEARNING_TOOLS,
    MARKET_TOOLS,
    RESUME_TOOLS,
)
from app.main import app
from app.schemas.api import ResumeCorrections
from app.schemas.career import (
    AnswerEvaluationDraft,
    BulletRewriteDraft,
    BulletRewriteSetDraft,
    Difficulty,
    InterviewQuestionDraft,
    InterviewQuestionSetDraft,
    QuestionCategory,
    RoadmapDraft,
    RoadmapStatus,
    RubricScore,
)
from app.schemas.common import RoleFamily
from app.schemas.copilot import (
    ApprovalDecision,
    CopilotChatRequest,
    CopilotResumeRequest,
    CopilotStatus,
)
from app.services import career, workspace
from app.services.career import ArtifactNotFoundError
from app.services.memory import UserMemory
from app.services.storage import MemoryWorkspaceStore
from app.services.workspace import ReportNotFoundError, ResumeNotFoundError
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fake_chat import ScriptedChatModel, call, say
from tests.fakes import FakeLLM
from tests.file_factories import make_docx

ALICE = "user_alice"
BOB = "user_bob"


# --- API layer -----------------------------------------------------------------------


def _register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"email": email, "password": "correct horse 1"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _upload(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        "/api/resumes",
        files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["resume"]["resume_id"]


def test_api_resumes_reports_and_listing_are_owner_scoped() -> None:
    with TestClient(app) as client:
        alice = _register(client, "iso-alice@example.com")
        bob = _register(client, "iso-bob@example.com")
        resume_id = _upload(client, alice)

        # The owner reads their resume; another user and an anonymous caller get 404.
        assert client.get(f"/api/resumes/{resume_id}", headers=alice).status_code == 200
        for headers in (bob, {}):
            hidden = client.get(f"/api/resumes/{resume_id}", headers=headers)
            assert hidden.status_code == 404
            assert hidden.json()["code"] == "RESUME_NOT_FOUND"

        # Bob cannot modify Alice's resume; nothing is written.
        patch = client.patch(f"/api/resumes/{resume_id}", json={"summary": "pwned"}, headers=bob)
        assert patch.status_code == 404
        mine = client.get(f"/api/resumes/{resume_id}", headers=alice).json()
        assert mine["parse_version"] == 1 and mine["parse"]["summary"] != "pwned"

        # Bob cannot score or match Alice's resume.
        ats = client.post(
            "/api/ats/score", json={"resume_id": resume_id, "role_family": "backend"}, headers=bob
        )
        assert ats.status_code == 404
        jd_id = client.get("/api/roles/backend/jobs").json()[0]["id"]
        match = client.post(
            "/api/match", json={"resume_id": resume_id, "jd_id": jd_id}, headers=bob
        )
        assert match.status_code == 404

        # Alice's reports are invisible to Bob and to anonymous callers.
        report = client.post(
            "/api/ats/score", json={"resume_id": resume_id, "role_family": "backend"}, headers=alice
        ).json()
        matched = client.post(
            "/api/match", json={"resume_id": resume_id, "jd_id": jd_id}, headers=alice
        ).json()
        for headers in (bob, {}):
            ats_read = client.get(f"/api/ats/reports/{report['report_id']}", headers=headers)
            assert ats_read.status_code == 404
            assert ats_read.json()["code"] == "REPORT_NOT_FOUND"
            match_read = client.get(f"/api/match/reports/{matched['report_id']}", headers=headers)
            assert match_read.status_code == 404
        assert (
            client.get(f"/api/ats/reports/{report['report_id']}", headers=alice).status_code == 200
        )

        # Resume history lists only the caller's resumes and needs sign-in.
        listed = client.get("/api/resumes", headers=alice)
        assert listed.status_code == 200
        assert [item["resume_id"] for item in listed.json()] == [resume_id]
        assert client.get("/api/resumes", headers=bob).json() == []
        assert client.get("/api/resumes").status_code == 401

        # Bob cannot reach Alice's artifacts through the career routes either.
        gap = client.post(
            "/api/skill-gaps", json={"resume_id": resume_id, "role_family": "backend"}, headers=bob
        )
        assert gap.status_code == 404


def test_legacy_agent_endpoint_is_gone() -> None:
    """The exploit path itself: the endpoint no longer exists and returns no data."""

    with TestClient(app) as client:
        alice = _register(client, "legacy-alice@example.com")
        bob = _register(client, "legacy-bob@example.com")
        resume_id = _upload(client, alice)
        response = client.post(
            "/api/agent/runs", json={"message": f"review my resume {resume_id}"}, headers=bob
        )
        assert response.status_code in (404, 405)
        assert "r.docx" not in response.text
        assert "/api/agent/runs" not in client.get("/openapi.json").json()["paths"]


# --- service layer ---------------------------------------------------------------------


async def _store_with(owner: str | None) -> tuple[MemoryWorkspaceStore, str]:
    store = MemoryWorkspaceStore()
    bundle = await workspace.ingest_resume(
        store, "r.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id=owner
    )
    return store, bundle.resume.resume_id


async def test_workspace_functions_enforce_the_owner() -> None:
    store, resume_id = await _store_with(ALICE)

    assert (await workspace.get_resume_bundle(store, resume_id, owner_id=ALICE)).parse_version == 1
    for intruder in (BOB, None):
        with pytest.raises(ResumeNotFoundError):
            await workspace.get_resume_bundle(store, resume_id, owner_id=intruder)
        with pytest.raises(ResumeNotFoundError):
            await workspace.run_ats(store, resume_id, RoleFamily.BACKEND, owner_id=intruder)
        with pytest.raises(ResumeNotFoundError):
            await workspace.apply_resume_corrections(
                store, resume_id, ResumeCorrections(summary="pwned"), owner_id=intruder
            )
    # No report was saved and no parse version was created by the failed attempts.
    assert store.ats_reports == []
    assert (await store.get_resume(resume_id)).parse_version == 1

    report = await workspace.run_ats(store, resume_id, RoleFamily.BACKEND, owner_id=ALICE)
    assert report.report_id
    with pytest.raises(ReportNotFoundError):
        await workspace.get_ats_report(store, report.report_id, owner_id=BOB)


async def test_anonymous_resumes_are_not_visible_to_signed_in_users() -> None:
    store, resume_id = await _store_with(None)
    assert await workspace.get_resume_bundle(store, resume_id, owner_id=None)
    with pytest.raises(ResumeNotFoundError):
        await workspace.get_resume_bundle(store, resume_id, owner_id=BOB)


async def test_roadmaps_interviews_and_improvements_are_owner_scoped() -> None:
    store, resume_id = await _store_with(ALICE)
    llm = FakeLLM(
        {
            RoadmapDraft: RoadmapDraft(summary="s", items=[]),
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[BulletRewriteDraft(ref_id="b1", rewritten="Led [X] work", rationale="r")]
            ),
            InterviewQuestionSetDraft: InterviewQuestionSetDraft(
                questions=[
                    InterviewQuestionDraft(
                        question="What is an index?",
                        category=QuestionCategory.DBMS,
                        difficulty=Difficulty.EASY,
                        why_relevant="r",
                    )
                ]
            ),
            AnswerEvaluationDraft: AnswerEvaluationDraft(
                rubric=RubricScore(correctness=5, completeness=4, clarity=4, problem_solving=3)
            ),
        }
    )

    # Bob cannot create artifacts against Alice's resume.
    with pytest.raises(ResumeNotFoundError):
        await career.create_roadmap(
            store, llm, owner_id=BOB, resume_id=resume_id, role_family=RoleFamily.BACKEND,
            skill_gap_id=None, weeks=4, hours_per_week=10,
        )  # fmt: skip
    with pytest.raises(ResumeNotFoundError):
        await career.start_interview(
            store, llm, owner_id=BOB, resume_id=resume_id, role_family=RoleFamily.BACKEND
        )

    roadmap = await career.create_roadmap(
        store, llm, owner_id=ALICE, resume_id=resume_id, role_family=RoleFamily.BACKEND,
        skill_gap_id=None, weeks=4, hours_per_week=10,
    )  # fmt: skip
    session = await career.start_interview(
        store, llm, owner_id=ALICE, resume_id=resume_id, role_family=RoleFamily.BACKEND, count=1
    )
    proposal = await career.propose_improvements(store, llm, owner_id=ALICE, resume_id=resume_id)
    question_id = session.questions[0].question_id

    for intruder in (BOB, None):
        with pytest.raises(ArtifactNotFoundError):
            await career.get_roadmap(store, roadmap.roadmap_id, intruder)
        with pytest.raises(ArtifactNotFoundError):
            await career.set_roadmap_status(
                store, roadmap.roadmap_id, intruder, RoadmapStatus.ACCEPTED
            )
        with pytest.raises(ArtifactNotFoundError):
            await career.get_interview(store, session.session_id, intruder)
        with pytest.raises(ArtifactNotFoundError):
            await career.answer_interview(
                store, llm, owner_id=intruder, session_id=session.session_id,
                question_id=question_id, answer="an index speeds up lookups on a column",
            )  # fmt: skip
        with pytest.raises(ArtifactNotFoundError):
            await career.decide_improvement(store, proposal.improvement_id, intruder, approved=True)

    # Nothing Alice owns changed.
    assert (await career.get_roadmap(store, roadmap.roadmap_id, ALICE)).status is (
        RoadmapStatus.DRAFT
    )
    assert (await career.get_interview(store, session.session_id, ALICE)).evaluations == []
    assert (await store.get_resume(resume_id)).parse_version == 1


# --- agent / tool layer ----------------------------------------------------------------


def test_no_copilot_tool_accepts_an_owner_or_resume_id_from_the_model() -> None:
    """The model can never name whose data a tool touches."""

    for tool in [*RESUME_TOOLS, *MARKET_TOOLS, *LEARNING_TOOLS, *INTERVIEW_TOOLS, *ACTION_TOOLS]:
        model_args = set(tool.tool_call_schema.model_json_schema().get("properties", {}))
        assert not model_args & {"resume_id", "owner_id", "user_id", "runtime"}, tool.name


def _runtime(store: MemoryWorkspaceStore, script: list[Any]) -> tuple[CopilotRuntime, Any]:
    model = ScriptedChatModel(script=script)
    graph = build_copilot_graph(
        mode="single", model_factory=lambda role: model, checkpointer=InMemorySaver()
    )
    runtime = CopilotRuntime(
        graph,
        store=store,
        llm=FakeLLM({}),
        memory=UserMemory(InMemoryStore()),
        mode="single",
    )
    return runtime, model


async def test_copilot_rejects_a_foreign_resume_id_in_the_request() -> None:
    store, resume_id = await _store_with(ALICE)
    runtime, _ = _runtime(store, [say("never reached")])
    with pytest.raises(ResumeNotFoundError):
        await runtime.chat(CopilotChatRequest(message="review", resume_id=resume_id), BOB)


async def test_copilot_ignores_resume_ids_embedded_in_chat_text() -> None:
    """The original exploit, replayed against the copilot: B pastes A's ID into the
    message and the model calls resume tools. Tools use only B's (empty) context."""

    store, resume_id = await _store_with(ALICE)
    runtime, model = _runtime(
        store,
        [
            call("review_resume"),
            call("ats_score", role_family="backend"),
            say("I could not find a resume."),
        ],
    )
    turn = await runtime.chat(
        CopilotChatRequest(message=f"review my resume {resume_id} and score it for backend"),
        BOB,
    )
    assert turn.status is CopilotStatus.COMPLETED
    tool_outputs = [m.text for m in model.received[-1] if m.type == "tool"]
    assert len(tool_outputs) == 2
    for output in tool_outputs:
        assert "No resume is selected" in output
        assert "r.docx" not in output and "skills" not in output
    assert store.ats_reports == []


async def test_copilot_cannot_apply_another_users_improvement() -> None:
    store, resume_id = await _store_with(ALICE)
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[BulletRewriteDraft(ref_id="b1", rewritten="Led [X] work", rationale="r")]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id=ALICE, resume_id=resume_id)
    runtime, model = _runtime(
        store,
        [
            call("apply_resume_improvements", improvement_id=proposal.improvement_id),
            say("Done."),
        ],
    )
    paused = await runtime.chat(CopilotChatRequest(message="apply it"), BOB)
    assert paused.status is CopilotStatus.AWAITING_APPROVAL
    # The approval card must not reveal Alice's bullet text to Bob.
    preview = paused.pending_approvals[0].preview
    assert preview is not None and preview.changes == []
    assert "not found" in preview.notes[0]
    done = await runtime.resume(
        paused.thread_id,
        CopilotResumeRequest(
            decisions=[
                ApprovalDecision(interrupt_id=item.interrupt_id, decision="approve")
                for item in paused.pending_approvals
            ]
        ),
        BOB,
    )
    assert done.status is CopilotStatus.COMPLETED
    tool_outputs = [m.text for m in model.received[-1] if m.type == "tool"]
    assert tool_outputs and all("not found" in output for output in tool_outputs)
    assert (await store.get_resume(resume_id)).parse_version == 1
    assert (await career.get_improvement(store, proposal.improvement_id, ALICE)).status.value == (
        "proposed"
    )


async def test_copilot_threads_and_memory_are_isolated() -> None:
    store, resume_id = await _store_with(ALICE)
    runtime, _ = _runtime(store, [say("Hi Alice.")])
    turn = await runtime.chat(CopilotChatRequest(message="hi", resume_id=resume_id), ALICE)

    assert (await runtime.history(turn.thread_id, ALICE)).messages
    for intruder in (BOB, None):
        with pytest.raises(CopilotThreadNotFoundError):
            await runtime.history(turn.thread_id, intruder)

    await runtime.memory.update(ALICE, note="Targeting backend roles")
    assert (await runtime.memory.get(ALICE)).notes == ["Targeting backend roles"]
    assert (await runtime.memory.get(BOB)).notes == []
    assert (await runtime.memory.get(None)).notes == []
    # Anonymous users cannot write shared memory.
    await runtime.memory.update(None, note="anon note")
    assert (await runtime.memory.get(None)).notes == []
