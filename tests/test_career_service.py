"""Career workflows over the memory store with a fake LLM."""

import pytest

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
from app.services.career import ArtifactNotFoundError, CareerInputError
from app.services.storage import MemoryWorkspaceStore
from app.services.workspace import ResumeNotFoundError
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fakes import FakeLLM
from tests.file_factories import make_docx


async def _owned_resume(owner: str | None = "user_a"):
    store = MemoryWorkspaceStore()
    bundle = await workspace.ingest_resume(
        store, "r.docx", make_docx(RESUME_TEXT), DOCX_MIME, owner_id=owner
    )
    return store, bundle.resume.resume_id


async def test_skill_gap_is_persisted_and_owner_scoped() -> None:
    store, resume_id = await _owned_resume()
    gap = await career.run_skill_gap(
        store, resume_id, owner_id="user_a", role_family=RoleFamily.BACKEND
    )
    assert gap.report_id and gap.report_id.startswith("gap_")
    assert len(gap.target_jd_ids) == 8
    assert (await career.get_skill_gap(store, gap.report_id, "user_a")).report_id == gap.report_id

    with pytest.raises(ArtifactNotFoundError):
        await career.get_skill_gap(store, gap.report_id, "user_b")
    with pytest.raises(ResumeNotFoundError):
        await career.run_skill_gap(
            store, resume_id, owner_id="user_b", role_family=RoleFamily.BACKEND
        )


async def test_skill_gap_with_a_retrieval_query_stays_in_the_family() -> None:
    store, resume_id = await _owned_resume()
    gap = await career.run_skill_gap(
        store,
        resume_id,
        owner_id="user_a",
        role_family=RoleFamily.BACKEND,
        query="java spring boot microservices",
    )
    jobs = [await workspace.get_job_or_404(jd_id) for jd_id in gap.target_jd_ids]
    assert all(job.role_family is RoleFamily.BACKEND for job in jobs)


async def test_roadmaps_are_versioned_and_one_is_accepted_at_a_time() -> None:
    store, resume_id = await _owned_resume()
    llm = FakeLLM({RoadmapDraft: RoadmapDraft(summary="s", items=[])})
    kwargs = dict(
        owner_id="user_a",
        resume_id=resume_id,
        skill_gap_id=None,
        role_family=RoleFamily.BACKEND,
        weeks=8,
        hours_per_week=10,
    )
    first = await career.create_roadmap(store, llm, **kwargs)
    second = await career.create_roadmap(store, llm, **kwargs)
    assert (first.version, second.version) == (1, 2)

    await career.set_roadmap_status(store, first.roadmap_id, "user_a", RoadmapStatus.ACCEPTED)
    await career.set_roadmap_status(store, second.roadmap_id, "user_a", RoadmapStatus.ACCEPTED)
    assert (await career.get_roadmap(store, first.roadmap_id, "user_a")).status is (
        RoadmapStatus.SUPERSEDED
    )


async def test_improvements_apply_only_after_approval_and_only_once() -> None:
    store, resume_id = await _owned_resume()
    bundle = await store.get_resume(resume_id)
    target = next(b for e in bundle.parse.experience for b in e.bullets)
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: lambda user: BulletRewriteSetDraft(
                rewrites=[
                    BulletRewriteDraft(ref_id=ref_id, rewritten=text, rationale="clearer")
                    # No digits: a rewrite may not introduce numbers absent from the original.
                    for ref_id, text in (
                        ("b1", "Delivered [X] billing improvements for the team"),
                        ("b2", "Shipped [N] reliability fixes across services"),
                    )
                ]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id="user_a", resume_id=resume_id)
    assert proposal.status is ImprovementStatus.PROPOSED
    assert len(proposal.rewrites) == 2
    # Proposing changes nothing.
    assert (await store.get_resume(resume_id)).parse_version == 1

    applied = await career.decide_improvement(
        store, proposal.improvement_id, "user_a", approved=True, accepted_indexes=[0]
    )
    assert applied.status is ImprovementStatus.APPLIED
    assert applied.applied_parse_version == 2
    after = await store.get_resume(resume_id)
    texts = [b.text for e in after.parse.experience for b in e.bullets] + [
        b.text for p in after.parse.projects for b in p.bullets
    ]
    assert proposal.rewrites[0].rewritten in texts
    assert proposal.rewrites[1].rewritten not in texts
    assert target.text  # sanity

    again = await career.decide_improvement(store, proposal.improvement_id, "user_a", approved=True)
    assert again.applied_parse_version == 2
    assert (await store.get_resume(resume_id)).parse_version == 2


async def test_rejected_improvements_change_nothing() -> None:
    store, resume_id = await _owned_resume()
    llm = FakeLLM(
        {
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[BulletRewriteDraft(ref_id="b1", rewritten="Led work", rationale="r")]
            )
        }
    )
    proposal = await career.propose_improvements(store, llm, owner_id="user_a", resume_id=resume_id)
    rejected = await career.decide_improvement(
        store, proposal.improvement_id, "user_a", approved=False
    )
    assert rejected.status is ImprovementStatus.REJECTED
    assert (await store.get_resume(resume_id)).parse_version == 1
    with pytest.raises(ArtifactNotFoundError):
        await career.decide_improvement(store, proposal.improvement_id, "user_b", approved=True)


async def test_interview_session_round_trip() -> None:
    store, resume_id = await _owned_resume()
    llm = FakeLLM(
        {
            InterviewQuestionSetDraft: InterviewQuestionSetDraft(
                questions=[
                    InterviewQuestionDraft(
                        question=f"Question {i}?",
                        category=QuestionCategory.DBMS,
                        difficulty=Difficulty.EASY,
                        why_relevant="relevant",
                    )
                    for i in range(3)
                ]
            ),
            AnswerEvaluationDraft: AnswerEvaluationDraft(
                rubric=RubricScore(correctness=5, completeness=4, clarity=4, problem_solving=3)
            ),
        }
    )
    session = await career.start_interview(
        store, llm, owner_id="user_a", resume_id=resume_id, role_family=RoleFamily.BACKEND, count=3
    )
    assert len(session.questions) == 3 and session.focus_skill_ids
    first = session.next_question()
    assert first is not None

    session, evaluation = await career.answer_interview(
        store,
        llm,
        owner_id="user_a",
        session_id=session.session_id,
        question_id=first.question_id,
        answer="An index is a data structure that speeds up lookups on a column.",
    )
    assert evaluation.score == 84.0
    assert session.next_question().question_id != first.question_id
    stored = await career.get_interview(store, session.session_id, "user_a")
    assert stored.average_score == 84.0

    with pytest.raises(CareerInputError):
        await career.answer_interview(
            store, llm, owner_id="user_a", session_id=session.session_id,
            question_id=first.question_id, answer="again with more than five words here",
        )  # fmt: skip


async def test_jd_specific_interview_targets_the_posting_and_lists_in_history() -> None:
    from app.services import catalog

    store, resume_id = await _owned_resume()
    posting = next(
        jd for jd in catalog.corpus_entries() if jd.role_family is RoleFamily.DEVOPS_CLOUD
    )
    llm = FakeLLM(
        {
            InterviewQuestionSetDraft: InterviewQuestionSetDraft(
                questions=[
                    InterviewQuestionDraft(
                        question="How would you roll out a change safely?",
                        category=QuestionCategory.DBMS,
                        difficulty=Difficulty.MEDIUM,
                        why_relevant="relevant",
                    )
                ]
            )
        }
    )
    session = await career.start_interview(
        store, llm, owner_id="user_a", resume_id=resume_id, role_family=None,
        jd_id=posting.id, count=1,
    )  # fmt: skip
    assert session.role_family is RoleFamily.DEVOPS_CLOUD  # taken from the posting
    assert session.jd_id == posting.id
    assert session.target_label == f"{posting.role} at {posting.company}"
    assert set(session.focus_skill_ids) <= set(posting.requirements.required_skills)
    prompt = llm.calls[0][2]
    assert "<job_posting>" in prompt and posting.company in prompt

    history = await career.list_interviews(store, "user_a", resume_id=resume_id)
    assert [s.session_id for s in history] == [session.session_id]
    assert await career.list_interviews(store, "user_b") == []
