"""Career workflows shared by REST routes and agent tools.

Every function takes an ``owner_id`` (the authenticated user, or None for anonymous
demo use) and enforces it on reads, so one user can never load another user's
artifacts by guessing an ID.
"""

import logging
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app.db.repositories.artifact_repository import ID_PREFIX, ArtifactKind
from app.intelligence.generation.interview import (
    InterviewError,
    evaluate_answer,
    generate_questions,
)
from app.intelligence.generation.llm import (
    GenerationError,
    GenerationRateLimitedError,
    StructuredLLM,
)
from app.intelligence.generation.resume_review import (
    ResumeReviewError,
    apply_rewrites,
    generate_feedback,
    rewrite_bullets,
)
from app.intelligence.generation.roadmap import RoadmapError, generate_roadmap
from app.intelligence.scoring.skill_gap import SkillGapError, compute_skill_gap
from app.schemas.api import ResumeBundle, ResumeCorrections
from app.schemas.career import (
    AnswerEvaluation,
    ImprovementStatus,
    InterviewSession,
    QuestionCategory,
    ResumeFeedback,
    ResumeImprovement,
    Roadmap,
    RoadmapStatus,
)
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription
from app.schemas.retrieval import JDQuery, RetrievalResult
from app.schemas.skill_gap import SkillGapReport
from app.services import catalog, workspace
from app.services.retrieval import get_jd_retriever
from app.services.storage import WorkspaceStore
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)


class ArtifactNotFoundError(WorkspaceError):
    status_code = 404
    code = "ARTIFACT_NOT_FOUND"


class CareerInputError(WorkspaceError):
    status_code = 422
    code = "INVALID_REQUEST"


class LLMUnavailableError(WorkspaceError):
    status_code = 503
    code = "LLM_UNAVAILABLE"


class LLMRateLimitedError(LLMUnavailableError):
    status_code = 429
    code = "LLM_RATE_LIMITED"


def _llm_error(exc: GenerationError) -> LLMUnavailableError:
    if isinstance(exc, GenerationRateLimitedError):
        return LLMRateLimitedError(str(exc))
    return LLMUnavailableError(str(exc))


# --- generic artifact helpers ------------------------------------------------------


def new_id(kind: ArtifactKind) -> str:
    return f"{ID_PREFIX[kind]}_{uuid4().hex}"


async def _save(
    store: WorkspaceStore,
    kind: ArtifactKind,
    artifact_id: str,
    model: Any,
    *,
    owner_id: str | None,
    resume_id: str,
) -> None:
    await store.put_artifact(
        kind,
        artifact_id,
        model.model_dump(mode="json"),
        owner_id=owner_id,
        resume_id=resume_id,
    )


async def _load(
    store: WorkspaceStore, kind: ArtifactKind, artifact_id: str, owner_id: str | None
) -> dict[str, Any]:
    payload = await store.get_artifact(kind, artifact_id)
    if payload is None or await store.artifact_owner(kind, artifact_id) != owner_id:
        # Same response for "missing" and "not yours": IDs are not an oracle.
        raise ArtifactNotFoundError(f"{kind.value.replace('_', ' ').capitalize()} not found.")
    return payload


async def resume_for_owner(
    store: WorkspaceStore, resume_id: str, owner_id: str | None
) -> ResumeBundle:
    bundle = await workspace.get_resume_bundle(store, resume_id)
    if bundle.resume.owner_id != owner_id:
        raise workspace.ResumeNotFoundError("Resume not found.")
    return bundle


# --- retrieval ---------------------------------------------------------------------


def retrieve_jds(query: JDQuery) -> RetrievalResult:
    return get_jd_retriever().retrieve(query)


def resolve_targets(
    *,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    jd_ids: list[str] | None = None,
    query: str | None = None,
    top_k: int = 8,
) -> list[JobDescription]:
    """Explicit IDs win; otherwise retrieve by query within the family; else the family."""

    if jd_ids:
        jobs = [workspace.get_job_or_404(jd_id) for jd_id in dict.fromkeys(jd_ids)]
        wrong = [job.id for job in jobs if job.role_family != role_family]
        if wrong:
            raise workspace.TargetMismatchError(
                f"Jobs {wrong} do not belong to the {role_family.value} family."
            )
        return jobs
    if query:
        result = retrieve_jds(
            JDQuery(text=query, role_family=role_family, seniority=seniority, top_k=top_k)
        )
        jobs = [job for r in result.results if (job := catalog.get_job(r.jd_id)) is not None]
        if jobs:
            return jobs
    return list(workspace.select_ats_targets(role_family, seniority=seniority))


# --- skill gap ---------------------------------------------------------------------


async def run_skill_gap(
    store: WorkspaceStore,
    resume_id: str,
    *,
    owner_id: str | None,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    jd_ids: list[str] | None = None,
    query: str | None = None,
) -> SkillGapReport:
    bundle = await resume_for_owner(store, resume_id, owner_id)
    targets = resolve_targets(
        role_family=role_family, seniority=seniority, jd_ids=jd_ids, query=query
    )
    try:
        report = compute_skill_gap(
            bundle.parse,
            targets,
            resume_id=resume_id,
            role_family=role_family,
            seniority=seniority,
        )
    except SkillGapError as exc:
        raise CareerInputError(str(exc)) from exc
    report = report.model_copy(update={"report_id": new_id(ArtifactKind.SKILL_GAP)})
    await _save(
        store, ArtifactKind.SKILL_GAP, report.report_id or "", report,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return report


async def get_skill_gap(
    store: WorkspaceStore, report_id: str, owner_id: str | None
) -> SkillGapReport:
    return SkillGapReport.model_validate(
        await _load(store, ArtifactKind.SKILL_GAP, report_id, owner_id)
    )


async def latest_skill_gap(
    store: WorkspaceStore, resume_id: str, owner_id: str | None
) -> SkillGapReport | None:
    items = await store.list_artifacts(
        ArtifactKind.SKILL_GAP, owner_id=owner_id, resume_id=resume_id, limit=1
    )
    return SkillGapReport.model_validate(items[0]) if items else None


# --- roadmap -----------------------------------------------------------------------


async def create_roadmap(
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    owner_id: str | None,
    resume_id: str,
    skill_gap_id: str | None,
    role_family: RoleFamily | None,
    weeks: int,
    hours_per_week: float,
    seniority: Seniority | None = None,
) -> Roadmap:
    bundle = await resume_for_owner(store, resume_id, owner_id)
    if skill_gap_id:
        gap = await get_skill_gap(store, skill_gap_id, owner_id)
    else:
        if role_family is None:
            raise CareerInputError("A role family or a skill-gap ID is required.")
        gap = await run_skill_gap(
            store, resume_id, owner_id=owner_id, role_family=role_family, seniority=seniority
        )
    try:
        roadmap = await generate_roadmap(
            llm, bundle.parse, gap, weeks=weeks, hours_per_week=hours_per_week
        )
    except RoadmapError as exc:
        raise CareerInputError(str(exc)) from exc
    except GenerationError as exc:
        raise _llm_error(exc) from exc

    previous = await store.list_artifacts(
        ArtifactKind.ROADMAP, owner_id=owner_id, resume_id=resume_id, limit=1
    )
    version = (previous[0].get("version", 0) + 1) if previous else 1
    roadmap = roadmap.model_copy(
        update={"roadmap_id": new_id(ArtifactKind.ROADMAP), "version": version}
    )
    await _save(
        store, ArtifactKind.ROADMAP, roadmap.roadmap_id or "", roadmap,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return roadmap


async def get_roadmap(store: WorkspaceStore, roadmap_id: str, owner_id: str | None) -> Roadmap:
    return Roadmap.model_validate(await _load(store, ArtifactKind.ROADMAP, roadmap_id, owner_id))


async def set_roadmap_status(
    store: WorkspaceStore, roadmap_id: str, owner_id: str | None, status: RoadmapStatus
) -> Roadmap:
    roadmap = await get_roadmap(store, roadmap_id, owner_id)
    if status is RoadmapStatus.ACCEPTED:
        # Only one accepted roadmap per resume: older accepted ones are superseded.
        for item in await store.list_artifacts(
            ArtifactKind.ROADMAP, owner_id=owner_id, resume_id=roadmap.resume_id, limit=50
        ):
            if item.get("status") == RoadmapStatus.ACCEPTED and item["roadmap_id"] != roadmap_id:
                older = Roadmap.model_validate(item).model_copy(
                    update={"status": RoadmapStatus.SUPERSEDED}
                )
                await _save(
                    store, ArtifactKind.ROADMAP, older.roadmap_id or "", older,
                    owner_id=owner_id, resume_id=older.resume_id,
                )  # fmt: skip
    updated = roadmap.model_copy(update={"status": status})
    await _save(
        store, ArtifactKind.ROADMAP, roadmap_id, updated,
        owner_id=owner_id, resume_id=roadmap.resume_id,
    )  # fmt: skip
    return updated


# --- resume feedback and improvements ------------------------------------------------


async def create_feedback(
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    owner_id: str | None,
    resume_id: str,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
) -> ResumeFeedback:
    bundle = await resume_for_owner(store, resume_id, owner_id)
    ats = await workspace.run_ats(store, resume_id, role_family, seniority=seniority)
    gap = await run_skill_gap(
        store, resume_id, owner_id=owner_id, role_family=role_family, seniority=seniority
    )
    try:
        feedback = await generate_feedback(llm, bundle.parse, ats, gap)
    except GenerationError as exc:
        raise _llm_error(exc) from exc
    if feedback.dropped_claims:
        logger.info("feedback.dropped_claims count=%s", len(feedback.dropped_claims))
    feedback = feedback.model_copy(update={"feedback_id": new_id(ArtifactKind.RESUME_FEEDBACK)})
    await _save(
        store, ArtifactKind.RESUME_FEEDBACK, feedback.feedback_id or "", feedback,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return feedback


async def propose_improvements(
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    owner_id: str | None,
    resume_id: str,
    role_family: RoleFamily | None = None,
    limit: int = 6,
) -> ResumeImprovement:
    bundle = await resume_for_owner(store, resume_id, owner_id)
    targets: list[str] = []
    if role_family is not None:
        gap = await latest_skill_gap(store, resume_id, owner_id)
        if gap is not None and gap.role_family == role_family:
            targets = gap.matched[:10]
    try:
        rewrites, rejected = await rewrite_bullets(
            llm, bundle.parse, target_skill_ids=targets, limit=limit
        )
    except ResumeReviewError as exc:
        raise CareerInputError(str(exc)) from exc
    except GenerationError as exc:
        raise _llm_error(exc) from exc
    improvement = ResumeImprovement(
        improvement_id=new_id(ArtifactKind.RESUME_IMPROVEMENT),
        resume_id=resume_id,
        base_parse_version=bundle.parse_version,
        role_family=role_family,
        rewrites=rewrites,
        rejected=rejected,
    )
    await _save(
        store, ArtifactKind.RESUME_IMPROVEMENT, improvement.improvement_id or "", improvement,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return improvement


async def get_improvement(
    store: WorkspaceStore, improvement_id: str, owner_id: str | None
) -> ResumeImprovement:
    return ResumeImprovement.model_validate(
        await _load(store, ArtifactKind.RESUME_IMPROVEMENT, improvement_id, owner_id)
    )


async def decide_improvement(
    store: WorkspaceStore,
    improvement_id: str,
    owner_id: str | None,
    *,
    approved: bool,
    accepted_indexes: list[int] | None = None,
) -> ResumeImprovement:
    """Apply (all or selected) rewrites as a new parse version, or reject them.

    Idempotent: deciding an already-decided proposal returns it unchanged.
    """

    improvement = await get_improvement(store, improvement_id, owner_id)
    if improvement.status is not ImprovementStatus.PROPOSED:
        return improvement
    if not approved:
        updated = improvement.model_copy(update={"status": ImprovementStatus.REJECTED})
    else:
        chosen = improvement.rewrites
        if accepted_indexes is not None:
            bad = [i for i in accepted_indexes if not 0 <= i < len(improvement.rewrites)]
            if bad:
                raise CareerInputError(f"Unknown rewrite indexes: {bad}")
            chosen = [improvement.rewrites[i] for i in dict.fromkeys(accepted_indexes)]
        if not chosen:
            raise CareerInputError("Select at least one rewrite to apply.")
        bundle = await resume_for_owner(store, improvement.resume_id, owner_id)
        try:
            payload = apply_rewrites(bundle.parse, chosen)
            corrections = ResumeCorrections.model_validate(payload)
        except ResumeReviewError as exc:
            raise CareerInputError(str(exc)) from exc
        except ValidationError as exc:
            raise CareerInputError("The rewrites produced an invalid resume.") from exc
        applied = await workspace.apply_resume_corrections(
            store, improvement.resume_id, corrections
        )
        updated = improvement.model_copy(
            update={
                "status": ImprovementStatus.APPLIED,
                "applied_parse_version": applied.parse_version,
            }
        )
    await _save(
        store, ArtifactKind.RESUME_IMPROVEMENT, improvement_id, updated,
        owner_id=owner_id, resume_id=improvement.resume_id,
    )  # fmt: skip
    return updated


# --- interviews --------------------------------------------------------------------


async def start_interview(
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    owner_id: str | None,
    resume_id: str,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    count: int = 6,
    categories: list[QuestionCategory] | None = None,
    focus_skill_ids: list[str] | None = None,
) -> InterviewSession:
    bundle = await resume_for_owner(store, resume_id, owner_id)
    focus = list(focus_skill_ids or [])
    if not focus:
        gap = await latest_skill_gap(store, resume_id, owner_id)
        if gap is None or gap.role_family != role_family:
            gap = await run_skill_gap(
                store, resume_id, owner_id=owner_id, role_family=role_family, seniority=seniority
            )
        # Interview on what the role needs: what the candidate claims plus key gaps.
        focus = gap.matched[:6] + [d.skill_id for d in gap.priority_gaps(4)]
    try:
        questions = await generate_questions(
            llm,
            bundle.parse,
            role_family=role_family,
            seniority=seniority,
            focus_skill_ids=focus,
            count=count,
            categories=categories,
        )
    except InterviewError as exc:
        raise CareerInputError(str(exc)) from exc
    except GenerationError as exc:
        raise _llm_error(exc) from exc
    session = InterviewSession(
        session_id=new_id(ArtifactKind.INTERVIEW_SESSION),
        resume_id=resume_id,
        role_family=role_family,
        seniority=seniority,
        focus_skill_ids=focus,
        questions=questions,
    )
    await _save(
        store, ArtifactKind.INTERVIEW_SESSION, session.session_id or "", session,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return session


async def get_interview(
    store: WorkspaceStore, session_id: str, owner_id: str | None
) -> InterviewSession:
    return InterviewSession.model_validate(
        await _load(store, ArtifactKind.INTERVIEW_SESSION, session_id, owner_id)
    )


async def answer_interview(
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    owner_id: str | None,
    session_id: str,
    question_id: str,
    answer: str,
) -> tuple[InterviewSession, AnswerEvaluation]:
    session = await get_interview(store, session_id, owner_id)
    question = next((q for q in session.questions if q.question_id == question_id), None)
    if question is None:
        raise ArtifactNotFoundError("Question not found in this interview session.")
    if any(item.question_id == question_id for item in session.evaluations):
        raise CareerInputError("This question has already been answered.")
    try:
        evaluation = await evaluate_answer(llm, question, answer)
    except GenerationError as exc:
        raise _llm_error(exc) from exc
    session = session.model_copy(update={"evaluations": [*session.evaluations, evaluation]})
    await _save(
        store, ArtifactKind.INTERVIEW_SESSION, session_id, session,
        owner_id=owner_id, resume_id=session.resume_id,
    )  # fmt: skip
    return session, evaluation
