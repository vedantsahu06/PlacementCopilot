"""State transitions stay correct when requests race.

The memory store never yields to the event loop on its own, so `asyncio.gather` would
run racing calls one after another. `YieldingStore` suspends before every store call,
which interleaves the racing coroutines at each read and write, as real I/O would.
"""

import asyncio
from typing import Any

from app.db.repositories.artifact_repository import ArtifactKind
from app.schemas.career import (
    AnswerEvaluationDraft,
    BulletRewriteDraft,
    BulletRewriteSetDraft,
    Difficulty,
    ImprovementStatus,
    InterviewQuestionDraft,
    InterviewQuestionSetDraft,
    QuestionCategory,
    RoadmapDraft,
    RoadmapStatus,
    RubricScore,
)
from app.schemas.common import RoleFamily
from app.services import career, workspace
from app.services.career import CareerInputError
from app.services.storage import MemoryWorkspaceStore
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fakes import FakeLLM
from tests.file_factories import make_docx

OWNER = "user_a"


class YieldingStore:
    def __init__(self, inner: MemoryWorkspaceStore) -> None:
        self.inner = inner

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.inner, name)
        if not callable(attr) or not asyncio.iscoroutinefunction(attr):
            return attr

        async def call(*args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(0)
            result = await attr(*args, **kwargs)
            await asyncio.sleep(0)
            return result

        return call


class SlowLLM(FakeLLM):
    async def generate(self, schema: Any, system: str, user: str) -> Any:
        await asyncio.sleep(0.01)
        return await super().generate(schema, system, user)


async def _store_with_resume() -> tuple[YieldingStore, str]:
    inner = MemoryWorkspaceStore()
    bundle = await workspace.ingest_resume(
        inner, "r.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id=OWNER
    )
    return YieldingStore(inner), bundle.resume.resume_id


async def test_concurrent_approvals_apply_an_improvement_exactly_once() -> None:
    store, resume_id = await _store_with_resume()
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[
                    BulletRewriteDraft(
                        ref_id="b1", rewritten="Delivered [X] billing improvements", rationale="r"
                    )
                ]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id=OWNER, resume_id=resume_id)

    results = await asyncio.gather(
        *(
            career.decide_improvement(store, proposal.improvement_id, OWNER, approved=True)
            for _ in range(8)
        )
    )

    assert {r.status for r in results} == {ImprovementStatus.APPLIED}
    assert (await store.get_resume(resume_id)).parse_version == 2  # one new version, not 8
    final = await career.get_improvement(store, proposal.improvement_id, OWNER)
    assert final.applied_parse_version == 2


async def test_approve_and_reject_race_has_one_outcome() -> None:
    store, resume_id = await _store_with_resume()
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[BulletRewriteDraft(ref_id="b1", rewritten="Led [X] work", rationale="r")]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id=OWNER, resume_id=resume_id)

    approve, reject = await asyncio.gather(
        career.decide_improvement(store, proposal.improvement_id, OWNER, approved=True),
        career.decide_improvement(store, proposal.improvement_id, OWNER, approved=False),
    )

    final = await career.get_improvement(store, proposal.improvement_id, OWNER)
    assert approve.status is reject.status is final.status
    version = (await store.get_resume(resume_id)).parse_version
    assert version == (2 if final.status is ImprovementStatus.APPLIED else 1)


async def test_a_failed_apply_releases_the_claim(monkeypatch: Any) -> None:
    store, resume_id = await _store_with_resume()
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[BulletRewriteDraft(ref_id="b1", rewritten="Led [X] work", rationale="r")]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id=OWNER, resume_id=resume_id)

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(workspace, "apply_resume_corrections", boom)
    try:
        await career.decide_improvement(store, proposal.improvement_id, OWNER, approved=True)
    except RuntimeError:
        pass
    else:  # pragma: no cover - the failure must surface
        raise AssertionError("expected the apply failure to propagate")
    # The proposal is decidable again, not stuck as "applied" with no new version.
    still = await career.get_improvement(store, proposal.improvement_id, OWNER)
    assert still.status is ImprovementStatus.PROPOSED
    monkeypatch.undo()
    applied = await career.decide_improvement(store, proposal.improvement_id, OWNER, approved=True)
    assert applied.applied_parse_version == 2


def _interview_llm(count: int) -> SlowLLM:
    return SlowLLM(
        {
            InterviewQuestionSetDraft: InterviewQuestionSetDraft(
                questions=[
                    InterviewQuestionDraft(
                        question=f"Question {i}?",
                        category=QuestionCategory.DBMS,
                        difficulty=Difficulty.EASY,
                        why_relevant="relevant",
                    )
                    for i in range(count)
                ]
            ),
            AnswerEvaluationDraft: AnswerEvaluationDraft(
                rubric=RubricScore(correctness=5, completeness=4, clarity=4, problem_solving=3)
            ),
        }
    )


async def test_the_same_question_is_graded_once_under_concurrent_submits() -> None:
    store, resume_id = await _store_with_resume()
    llm = _interview_llm(3)
    session = await career.start_interview(
        store, llm, owner_id=OWNER, resume_id=resume_id, role_family=RoleFamily.BACKEND, count=3
    )
    question_id = session.questions[0].question_id
    answer = "An index is a data structure that speeds up lookups on a column."

    outcomes = await asyncio.gather(
        *(
            career.answer_interview(
                store,
                llm,
                owner_id=OWNER,
                session_id=session.session_id,
                question_id=question_id,
                answer=answer,
            )  # fmt: skip
            for _ in range(5)
        ),
        return_exceptions=True,
    )

    graded = [o for o in outcomes if not isinstance(o, BaseException)]
    refused = [o for o in outcomes if isinstance(o, CareerInputError)]
    assert len(graded) == 1 and len(refused) == 4
    stored = await career.get_interview(store, session.session_id, OWNER)
    assert [e.question_id for e in stored.evaluations] == [question_id]


async def test_answers_to_different_questions_are_all_kept() -> None:
    store, resume_id = await _store_with_resume()
    llm = _interview_llm(4)
    session = await career.start_interview(
        store, llm, owner_id=OWNER, resume_id=resume_id, role_family=RoleFamily.BACKEND, count=4
    )
    answer = "A transaction groups writes so they commit or roll back together."

    await asyncio.gather(
        *(
            career.answer_interview(
                store,
                llm,
                owner_id=OWNER,
                session_id=session.session_id,
                question_id=q.question_id,
                answer=answer,
            )  # fmt: skip
            for q in session.questions
        )
    )

    stored = await career.get_interview(store, session.session_id, OWNER)
    assert sorted(e.question_id for e in stored.evaluations) == sorted(
        q.question_id for q in session.questions
    )  # no lost update


async def test_concurrent_roadmap_acceptance_leaves_exactly_one_accepted() -> None:
    store, resume_id = await _store_with_resume()
    llm = FakeLLM({RoadmapDraft: RoadmapDraft(summary="s", items=[])})
    roadmaps = [
        await career.create_roadmap(
            store,
            llm,
            owner_id=OWNER,
            resume_id=resume_id,
            skill_gap_id=None,
            role_family=RoleFamily.BACKEND,
            weeks=4,
            hours_per_week=10,
        )  # fmt: skip
        for _ in range(4)
    ]

    await asyncio.gather(
        *(
            career.set_roadmap_status(store, r.roadmap_id, OWNER, RoadmapStatus.ACCEPTED)
            for r in roadmaps
        )
    )

    statuses = [(await career.get_roadmap(store, r.roadmap_id, OWNER)).status for r in roadmaps]
    assert statuses.count(RoadmapStatus.ACCEPTED) == 1
    assert statuses.count(RoadmapStatus.SUPERSEDED) == 3


async def test_accepting_twice_is_idempotent() -> None:
    store, resume_id = await _store_with_resume()
    llm = FakeLLM({RoadmapDraft: RoadmapDraft(summary="s", items=[])})
    roadmap = await career.create_roadmap(
        store, llm, owner_id=OWNER, resume_id=resume_id, skill_gap_id=None,
        role_family=RoleFamily.BACKEND, weeks=4, hours_per_week=10,
    )  # fmt: skip
    first, second = await asyncio.gather(
        career.set_roadmap_status(store, roadmap.roadmap_id, OWNER, RoadmapStatus.ACCEPTED),
        career.set_roadmap_status(store, roadmap.roadmap_id, OWNER, RoadmapStatus.ACCEPTED),
    )
    assert first.status is second.status is RoadmapStatus.ACCEPTED
    assert first.accepted_at == second.accepted_at


async def test_compare_and_set_rejects_a_stale_revision() -> None:
    store = MemoryWorkspaceStore()
    kind = ArtifactKind.ROADMAP
    await store.put_artifact(kind, "rmap_1", {"n": 1}, owner_id=OWNER, resume_id="r")
    _, _, rev = await store.get_artifact_versioned(kind, "rmap_1")
    assert await store.replace_artifact_if(
        kind, "rmap_1", {"n": 2}, owner_id=OWNER, expected_rev=rev
    )
    assert not await store.replace_artifact_if(
        kind, "rmap_1", {"n": 3}, owner_id=OWNER, expected_rev=rev
    )  # stale
    assert not await store.replace_artifact_if(
        kind, "rmap_1", {"n": 3}, owner_id="user_b", expected_rev=rev + 1
    )  # foreign owner
    assert await store.get_artifact(kind, "rmap_1") == {"n": 2}
