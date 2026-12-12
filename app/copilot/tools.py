"""Copilot tools, grouped by the specialist that owns them.

Conventions:
* Tools read the owner, active resume, store, and LLM from ``ToolRuntime.context``;
  the model never supplies a user or resume ID, so it cannot reach other users' data.
* Outputs are compact JSON: a summary, small data, and an ``artifacts`` map of IDs.
  Full reports stay in storage and are fetched by the UI through REST.
* Domain failures become ``{"error": ...}`` results the agent can explain. Unexpected
  exceptions are logged and returned as a generic error, never as a stack trace.
* Specialist tools only read or draft. Changing saved data (applying resume rewrites,
  accepting a roadmap) happens in supervisor-level action tools that require approval.
"""

import functools
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, tool

from app.copilot.context import CopilotContext
from app.schemas.career import QuestionCategory, RoadmapStatus
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jobs import JobSearchRequest
from app.services import career, workspace
from app.services.memory import record_finished_interview
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)

# Unparameterized on purpose: pydantic cannot build a validator for the context's
# protocol-typed fields. ``_ctx`` restores the static type.
Runtime = ToolRuntime


def _ctx(runtime: Runtime) -> CopilotContext:
    return cast(CopilotContext, runtime.context)


# Tools that change saved data and therefore need human approval.
APPROVAL_REQUIRED = ("apply_resume_improvements", "accept_roadmap")


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str, ensure_ascii=False)


# Seen in a live run: after start_mock_interview failed, the model wrote its own
# question and later graded the answer itself. Tool errors now say explicitly that the
# result must not be improvised.
_NO_SUBSTITUTE = (
    "This step produced no result. Tell the user it failed and offer to retry. Do not "
    "produce the result yourself: no self-written questions, scores, evaluations, "
    "roadmaps, feedback, rewrites, or postings."
)


def guarded(fn: Callable[..., Awaitable[dict[str, Any]]]) -> Callable[..., Awaitable[str]]:
    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return _dump(await fn(*args, **kwargs))
        except WorkspaceError as exc:
            return _dump({"error": exc.message, "code": exc.code, "instruction": _NO_SUBSTITUTE})
        except Exception:
            logger.exception("copilot tool %s failed", fn.__name__)
            return _dump(
                {
                    "error": f"The {fn.__name__} step failed unexpectedly.",
                    "instruction": _NO_SUBSTITUTE,
                }
            )

    return wrapper


def _resume_id(runtime: Runtime) -> str:
    resume_id = _ctx(runtime).resume_id
    if not resume_id:
        raise career.CareerInputError(
            "No resume is selected. Ask the user to upload or select a resume first."
        )
    return resume_id


# --- resume specialist -----------------------------------------------------------------


@tool
@guarded
async def review_resume(runtime: Runtime) -> dict[str, Any]:
    """Summarize the stored structured parse of the user's active resume: contact
    completeness, sections, skills, parse confidence, and warnings. Read-only."""

    ctx = _ctx(runtime)
    bundle = await career.resume_for_owner(ctx.store, _resume_id(runtime), ctx.owner_id)
    parse = bundle.parse
    return {
        "summary": f"{bundle.resume.filename}: {len(parse.skills)} skills, "
        f"{len(parse.experience)} experience entries, {len(parse.projects)} projects, "
        f"confidence {parse.confidence:.2f}.",
        "skills": [m.skill_id for m in parse.skills],
        "experience": [f"{e.title} at {e.company}" for e in parse.experience],
        "projects": [p.name for p in parse.projects],
        "warnings": [w.code for w in parse.warnings],
        "needs_review": parse.needs_review,
        "parse_version": bundle.parse_version,
    }


@tool
@guarded
async def ats_score(
    role_family: RoleFamily, runtime: Runtime, seniority: Seniority | None = None
) -> dict[str, Any]:
    """Run the deterministic ATS-style compatibility score of the active resume against
    the corpus postings for a role family. Returns the 0-100 score and its components."""

    ctx = _ctx(runtime)
    resume_id = _resume_id(runtime)
    report = await workspace.run_ats(
        ctx.store, resume_id, role_family, owner_id=ctx.owner_id, seniority=seniority
    )
    return {
        "score": report.total_score,
        "components": {c.component.value: round(c.score, 1) for c in report.components},
        "missing_keywords": report.missing_keywords[:12],
        "note": "Estimated compatibility score with transparent weights; not a vendor ATS.",
        "artifacts": {"ats_report_id": report.report_id},
    }


@tool
@guarded
async def resume_feedback(
    role_family: RoleFamily, runtime: Runtime, seniority: Seniority | None = None
) -> dict[str, Any]:
    """Full resume analysis for a role family: the ATS-style score, multi-posting skill
    coverage, strengths, weaknesses, and prioritized recommendations. It already runs the
    ATS score and skill gap internally, so do not also call ats_score for the same role."""

    ctx = _ctx(runtime)
    feedback = await career.create_feedback(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, resume_id=_resume_id(runtime),
        role_family=role_family, seniority=seniority,
    )  # fmt: skip
    return {
        "headline": feedback.headline,
        "ats_score": feedback.ats_score,
        "required_skill_coverage": feedback.required_coverage,
        "strengths": feedback.strengths,
        "weaknesses": feedback.weaknesses,
        "recommendations": [
            {"title": r.title, "detail": r.detail, "priority": r.priority.value}
            for r in feedback.recommendations
        ],
        "artifacts": {
            "feedback_id": feedback.feedback_id,
            "ats_report_id": feedback.ats_report_id,
            "skill_gap_id": feedback.skill_gap_id,
        },
    }


@tool
@guarded
async def propose_resume_improvements(
    runtime: Runtime, role_family: RoleFamily | None = None, limit: int = 6
) -> dict[str, Any]:
    """Draft rewrites for the weakest experience and project bullets. Nothing is saved:
    the result is a proposal with an improvement_id that the user must approve before
    it is applied. Rewrites never add numbers or skills that are not on the resume."""

    ctx = _ctx(runtime)
    proposal = await career.propose_improvements(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, resume_id=_resume_id(runtime),
        role_family=role_family, limit=max(1, min(limit, 12)),
    )  # fmt: skip
    return {
        "improvement_id": proposal.improvement_id,
        "status": proposal.status.value,
        "rewrites": [
            {"index": i, "where": r.entry_label, "before": r.original, "after": r.rewritten}
            for i, r in enumerate(proposal.rewrites)
        ],
        "rejected_by_safety_checks": len(proposal.rejected),
        "note": "Rewrites keep the original facts: they never add skills, keywords, or "
        "numbers that are not already on the resume. [X]-style placeholders mark outcomes "
        "the candidate should fill in. Nothing is saved until the user approves.",
        "artifacts": {"improvement_id": proposal.improvement_id},
    }


# --- job market specialist -------------------------------------------------------------


@tool
@guarded
async def search_jobs(
    query: str,
    runtime: Runtime,
    location: str | None = None,
    role_family: RoleFamily | None = None,
    seniority: Seniority | None = None,
    remote_only: bool = False,
    limit: int = 5,
) -> dict[str, Any]:
    """Search current job postings on the web (live job search). Returns individual
    postings with jd_id, company, role, location, required skills, and apply link. If
    live search is unavailable, results come from a saved snapshot and `source` is
    "corpus" with a `user_notice`; tell the user when that happens."""

    result = await career.search_jobs(
        JobSearchRequest(
            text=query, location=location, role_family=role_family, seniority=seniority,
            remote_only=remote_only, limit=max(1, min(limit, 10)),
        )
    )  # fmt: skip
    return {
        "source": result.source,
        "user_notice": result.fallback_reason,
        "jobs": [
            {
                "jd_id": job.id,
                "company": job.company,
                "role": job.role,
                "location": job.location,
                "work_mode": job.work_mode.value,
                "seniority": job.seniority.value,
                "required_skills": job.required_skills[:10],
                "apply_url": job.apply_url or (str(job.source_url) if job.source_url else None),
            }
            for job in result.jobs
        ],
    }


@tool
@guarded
async def role_insights(role_family: RoleFamily, runtime: Runtime) -> dict[str, Any]:
    """Market aggregates for a role family across the corpus: most demanded required
    and preferred skills, seniority mix, experience and education expectations."""

    insights = workspace.get_family_insights(role_family, top_n=10)
    return {
        "role_family": role_family.value,
        "postings": insights.total,
        "top_required_skills": [
            {"skill": s.name, "share": round(s.share, 2)} for s in insights.top_required_skills
        ],
        "top_preferred_skills": [s.name for s in insights.top_preferred_skills],
    }


@tool
@guarded
async def match_job(jd_id: str, runtime: Runtime) -> dict[str, Any]:
    """ATS check of the active resume against one specific posting (jd_id from
    search_jobs): rule-based ATS and match scores, plus an AI review that reads the
    actual posting (requirements met in other words, missing requirements, advice)."""

    ctx = _ctx(runtime)
    report = await career.job_fit(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, resume_id=_resume_id(runtime), jd_id=jd_id
    )
    review = report.review
    return {
        "job": f"{report.job.role} at {report.job.company}",
        "ats_score": report.ats.total_score,
        "match_score": report.match.total_score,
        "matched_skills": report.match.matched_skills,
        "missing_required_skills": report.match.missing_required_skills,
        "ai_review": None
        if review is None
        else {
            "summary": review.fit_summary,
            "met_in_other_words": [m.model_dump() for m in review.semantic_matches[:5]],
            "missing": [m.model_dump() for m in review.missing_requirements[:5]],
            "advice": review.advice,
        },
        "ai_review_unavailable": report.review_unavailable_reason,
        "artifacts": {
            "job_fit_id": report.fit_id,
            "ats_report_id": report.ats.report_id,
            "match_report_id": report.match.report_id,
        },
    }


# --- learning specialist ---------------------------------------------------------------


@tool
@guarded
async def skill_gap(
    role_family: RoleFamily,
    runtime: Runtime,
    seniority: Seniority | None = None,
    focus_query: str | None = None,
) -> dict[str, Any]:
    """Deterministic skill gap of the active resume across several postings of a role
    family. Separates requirements common to most postings from company-specific ones.
    Optional focus_query narrows the postings by meaning (for example "fintech java")."""

    ctx = _ctx(runtime)
    gap = await career.run_skill_gap(
        ctx.store, _resume_id(runtime), owner_id=ctx.owner_id, role_family=role_family,
        seniority=seniority, query=focus_query,
    )  # fmt: skip
    return {
        "postings_compared": len(gap.target_jd_ids),
        "required_coverage_pct": gap.required_coverage,
        "common_requirement_coverage_pct": gap.common_required_coverage,
        "matched": gap.matched,
        "missing_common": gap.missing_common,
        "missing_company_specific": gap.missing_specific[:10],
        "adjacent": gap.adjacent,
        "top_priorities": [
            {"skill": d.skill_id, "required_by": f"{len(d.required_by)}/{len(gap.target_jd_ids)}"}
            for d in gap.priority_gaps(6)
        ],
        "artifacts": {"skill_gap_id": gap.report_id},
    }


@tool
@guarded
async def create_roadmap(
    runtime: Runtime,
    role_family: RoleFamily | None = None,
    weeks: int = 8,
    hours_per_week: float = 10,
    skill_gap_id: str | None = None,
) -> dict[str, Any]:
    """Create a personalized, week-by-week learning roadmap from the skill gap (pass a
    skill_gap_id from skill_gap, or a role_family to compute one). Saved as a draft;
    the user must accept it before it becomes their active plan."""

    ctx = _ctx(runtime)
    roadmap = await career.create_roadmap(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, resume_id=_resume_id(runtime),
        skill_gap_id=skill_gap_id, role_family=role_family,
        weeks=max(1, min(weeks, 52)), hours_per_week=max(1.0, min(hours_per_week, 60.0)),
    )  # fmt: skip
    return {
        "roadmap_id": roadmap.roadmap_id,
        "status": roadmap.status.value,
        "summary": roadmap.summary,
        "plan": [
            {
                "weeks": f"{i.start_week}-{i.end_week}",
                "skill": i.name,
                "why": i.reason,
                "topics": i.topics[:5],
                "mini_project": i.mini_project.title if i.mini_project else None,
            }
            for i in roadmap.items
        ],
        "deferred": roadmap.deferred_skill_ids[:8],
        "practice_through_projects": roadmap.soft_skill_ids,
        "artifacts": {"roadmap_id": roadmap.roadmap_id},
    }


# --- interview specialist --------------------------------------------------------------


@tool
@guarded
async def start_mock_interview(
    role_family: RoleFamily,
    runtime: Runtime,
    count: int = 5,
    categories: list[QuestionCategory] | None = None,
    seniority: Seniority | None = None,
    jd_id: str | None = None,
) -> dict[str, Any]:
    """Start a mock interview grounded in the resume, the role, and the skill gaps.
    Pass jd_id to prepare for one specific posting (from search_jobs or an upload).
    Returns the questions; present them one at a time."""

    ctx = _ctx(runtime)
    session = await career.start_interview(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, resume_id=_resume_id(runtime),
        role_family=role_family, seniority=seniority, count=max(1, min(count, 10)),
        categories=categories, jd_id=jd_id,
    )  # fmt: skip
    return {
        "session_id": session.session_id,
        "questions": [
            {
                "question_id": q.question_id,
                "category": q.category.value,
                "difficulty": q.difficulty.value,
                "question": q.question,
            }
            for q in session.questions
        ],
        "artifacts": {"interview_session_id": session.session_id},
    }


@tool
@guarded
async def evaluate_interview_answer(
    answer: str,
    runtime: Runtime,
    question_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Score the candidate's answer with a fixed rubric and return feedback, missing
    concepts, a follow-up, and the next question. By default it grades the current
    (first unanswered) question of the latest interview for this resume, so pass only
    the answer, verbatim. Pass question_id only when the user answers a different
    question of that interview."""

    ctx = _ctx(runtime)
    # The interview's position lives in the stored session, not in the conversation,
    # so the model never has to remember or copy IDs.
    if session_id is None:
        session = await career.latest_interview(ctx.store, _resume_id(runtime), ctx.owner_id)
        if session is None or session.session_id is None:
            return {"error": "No mock interview has been started for this resume yet."}
        session_id = session.session_id
    else:
        session = await career.get_interview(ctx.store, session_id, ctx.owner_id)
    if question_id is None:
        current = session.next_question()
        if current is None:
            return {"error": "Every question in this interview has been answered."}
        question_id = current.question_id
    session, evaluation = await career.answer_interview(
        ctx.store, ctx.llm, owner_id=ctx.owner_id, session_id=session_id,
        question_id=question_id, answer=answer,
    )  # fmt: skip
    upcoming = session.next_question()
    await record_finished_interview(ctx.memory, ctx.owner_id, session)
    return {
        "question_id": question_id,
        "score": evaluation.score,
        "rubric": evaluation.rubric.model_dump(),
        "strengths": evaluation.strengths,
        "missing_concepts": evaluation.missing_concepts,
        "improvements": evaluation.improvements,
        "follow_up_question": evaluation.follow_up_question,
        "next_question": (
            {"question_id": upcoming.question_id, "question": upcoming.question}
            if upcoming
            else None
        ),
        "session_average": session.average_score,
        "artifacts": {"interview_session_id": session_id},
    }


# --- supervisor-level actions and memory -----------------------------------------------


@tool
@guarded
async def apply_resume_improvements(
    improvement_id: str, runtime: Runtime, accepted_indexes: list[int] | None = None
) -> dict[str, Any]:
    """Apply an approved resume-improvement proposal (all rewrites, or only the given
    indexes) as a new resume version. Requires the user's explicit approval."""

    ctx = _ctx(runtime)
    result = await career.decide_improvement(
        ctx.store, improvement_id, ctx.owner_id, approved=True,
        accepted_indexes=accepted_indexes,
    )  # fmt: skip
    return {
        "status": result.status.value,
        "resume_version": result.applied_parse_version,
        "artifacts": {"improvement_id": improvement_id},
    }


@tool
@guarded
async def accept_roadmap(roadmap_id: str, runtime: Runtime) -> dict[str, Any]:
    """Make a draft roadmap the user's active learning plan (any previously accepted
    roadmap is superseded). Requires the user's explicit approval."""

    ctx = _ctx(runtime)
    roadmap = await career.set_roadmap_status(
        ctx.store, roadmap_id, ctx.owner_id, RoadmapStatus.ACCEPTED
    )
    if ctx.owner_id is not None:
        await ctx.memory.update(ctx.owner_id, accepted_roadmap_id=roadmap_id)
    return {"status": roadmap.status.value, "artifacts": {"roadmap_id": roadmap_id}}


@tool
@guarded
async def save_preferences(
    runtime: Runtime,
    target_role_family: RoleFamily | None = None,
    seniority: Seniority | None = None,
    hours_per_week: float | None = None,
    weeks_available: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Remember preferences the user explicitly stated (target role, seniority, study
    time, a short note). Do not call for guesses or for things the user only asked about."""

    ctx = _ctx(runtime)
    if ctx.owner_id is None:
        return {"saved": False, "reason": "Sign in to save preferences across sessions."}
    profile = await ctx.memory.update(
        ctx.owner_id,
        target_role_family=target_role_family,
        seniority=seniority,
        hours_per_week=hours_per_week,
        weeks_available=weeks_available,
        note=note,
    )
    return {"saved": True, "profile": profile.prompt_summary()}


RESUME_TOOLS: list[BaseTool] = [
    review_resume,
    ats_score,
    resume_feedback,
    propose_resume_improvements,
]
MARKET_TOOLS: list[BaseTool] = [search_jobs, role_insights, match_job]
LEARNING_TOOLS: list[BaseTool] = [skill_gap, create_roadmap]
INTERVIEW_TOOLS: list[BaseTool] = [start_mock_interview, evaluate_interview_answer]
ACTION_TOOLS: list[BaseTool] = [apply_resume_improvements, accept_roadmap, save_preferences]
