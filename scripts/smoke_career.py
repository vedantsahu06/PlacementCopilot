"""Live check of every Gemini-backed career tool on the bundled sample resume.

Uses an in-memory store (nothing is persisted) and the configured retriever.

    uv run python -m scripts.smoke_career
"""

import asyncio
import json
import time
from pathlib import Path

from app.intelligence.generation.llm import GeminiStructuredLLM
from app.schemas.common import RoleFamily
from app.services import career, workspace
from app.services.storage import MemoryWorkspaceStore

SAMPLE = Path(__file__).resolve().parent.parent / "web" / "public" / "sample-resume.pdf"


async def main() -> None:
    store = MemoryWorkspaceStore()
    llm = GeminiStructuredLLM()
    bundle = await workspace.ingest_resume(
        store, SAMPLE.name, SAMPLE.read_bytes(), "application/pdf", owner_id=None
    )
    rid = bundle.resume.resume_id
    report: dict = {}

    async def timed(name, coro):
        started = time.perf_counter()
        result = await coro
        report[name] = {"seconds": round(time.perf_counter() - started, 1)}
        return result

    gap = await timed(
        "skill_gap",
        career.run_skill_gap(
            store,
            rid,
            owner_id=None,
            role_family=RoleFamily.BACKEND,
            query="python apis postgres cloud",
        ),  # fmt: skip
    )
    report["skill_gap"].update(
        targets=len(gap.target_jd_ids),
        required_coverage=gap.required_coverage,
        top_gaps=[d.skill_id for d in gap.priority_gaps(5)],
    )

    feedback = await timed(
        "feedback",
        career.create_feedback(store, llm, owner_id=None, resume_id=rid,
                               role_family=RoleFamily.BACKEND),
    )  # fmt: skip
    report["feedback"].update(
        headline=feedback.headline,
        ats=feedback.ats_score,
        strengths=feedback.strengths[:2],
        recommendations=[r.title for r in feedback.recommendations[:3]],
        dropped_claims=feedback.dropped_claims,
    )

    roadmap = await timed(
        "roadmap",
        career.create_roadmap(store, llm, owner_id=None, resume_id=rid,
                              skill_gap_id=gap.report_id, role_family=None,
                              weeks=8, hours_per_week=10),
    )  # fmt: skip
    report["roadmap"].update(
        items=[(i.skill_id, i.start_week, i.end_week, len(i.topics)) for i in roadmap.items],
        deferred=roadmap.deferred_skill_ids,
        first_project=roadmap.items[0].mini_project.title
        if roadmap.items[0].mini_project
        else None,
    )

    improvement = await timed(
        "improvements",
        career.propose_improvements(store, llm, owner_id=None, resume_id=rid, limit=4),
    )
    report["improvements"].update(
        accepted=[(r.original, r.rewritten) for r in improvement.rewrites],
        rejected=[(r.ref_id, r.reason) for r in improvement.rejected],
    )

    session = await timed(
        "interview",
        career.start_interview(store, llm, owner_id=None, resume_id=rid,
                               role_family=RoleFamily.BACKEND, count=5),
    )  # fmt: skip
    question = session.questions[0]
    _, evaluation = await timed(
        "evaluation",
        career.answer_interview(
            store,
            llm,
            owner_id=None,
            session_id=session.session_id or "",
            question_id=question.question_id,
            answer="I would add an index on the column and check the query plan with EXPLAIN.",
        ),  # fmt: skip
    )
    report["interview"].update(
        questions=[(q.category.value, q.difficulty.value, q.question) for q in session.questions]
    )
    report["evaluation"].update(score=evaluation.score, follow_up=evaluation.follow_up_question)
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    asyncio.run(main())
