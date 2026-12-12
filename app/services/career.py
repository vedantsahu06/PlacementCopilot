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
from app.intelligence.generation.job_fit import review_job_fit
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
from app.intelligence.jd import upload as jd_upload
from app.intelligence.jd.company_boards import normalize_company_name
from app.intelligence.jd.live import build_job
from app.intelligence.scoring.skill_gap import SkillGapError, compute_skill_gap
from app.intelligence.taxonomy import load_taxonomy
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
from app.schemas.jobs import (
    CompanyProfile,
    JobFitReport,
    JobSearchRequest,
    JobSearchResult,
    UploadedJD,
)
from app.schemas.retrieval import JDQuery, RetrievalResult
from app.schemas.skill_gap import SkillGapReport
from app.services import catalog, workspace
from app.services.company_boards import BoardFetchError, company_profile
from app.services.live_jobs import family_profiles, get_live_jobs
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


async def resolve_targets(
    *,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    jd_ids: list[str] | None = None,
    query: str | None = None,
    top_k: int = 8,
) -> list[JobDescription]:
    """Explicit IDs win; then live postings for the family; then the saved snapshot."""

    if jd_ids:
        jobs = [await workspace.get_job_or_404(jd_id) for jd_id in dict.fromkeys(jd_ids)]
        wrong = [job.id for job in jobs if job.role_family != role_family]
        if wrong:
            raise workspace.TargetMismatchError(
                f"Jobs {wrong} do not belong to the {role_family.value} family."
            )
        return jobs

    service = get_live_jobs()
    if service.live_enabled:
        label = role_family.value.replace("_", " ")
        text = query or f"{seniority.value + ' ' if seniority else ''}{label} developer"
        jobs, result = await service.search_jobs_for_family(
            JobSearchRequest(text=text, role_family=role_family, seniority=seniority, limit=10)
        )
        # Fewer than three live postings is too thin for a multi-posting gap.
        if result.source == "live" and len(jobs) >= 3:
            return jobs[:top_k]

    if query:
        result_c = retrieve_jds(
            JDQuery(text=query, role_family=role_family, seniority=seniority, top_k=top_k)
        )
        jobs = [job for r in result_c.results if (job := catalog.get_job(r.jd_id)) is not None]
        if jobs:
            return jobs
    return list(await workspace.select_ats_targets(role_family, seniority=seniority))


# --- job search and job fit --------------------------------------------------------


async def search_jobs(request: JobSearchRequest) -> JobSearchResult:
    return await get_live_jobs().search(request)


async def job_fit(
    store: WorkspaceStore,
    llm: StructuredLLM | None,
    *,
    owner_id: str | None,
    resume_id: str,
    jd_id: str,
    include_review: bool = True,
) -> JobFitReport:
    """Hybrid ATS for one posting: rule-based ATS + match, plus a checked LLM review.

    The review is optional: without an LLM, or if generation fails, the deterministic
    scores are still returned with ``review_unavailable_reason`` set.
    """

    bundle = await resume_for_owner(store, resume_id, owner_id)
    job = await job_for_owner(store, jd_id, owner_id)
    ats = await workspace.run_ats(store, resume_id, job.role_family, job=job)
    match = await workspace.run_match(store, resume_id, jd_id, job=job)
    company, company_reason = await company_context(
        job,
        {mention.skill_id for mention in bundle.parse.skills},
        # Spend job-search quota on a company lookup only when the user asked for this
        # specific posting (an upload), not for every fit in a batch.
        allow_search=job.source == "uploaded",
    )

    review = None
    reason = None
    if not include_review:
        reason = "Review not requested."
    elif llm is None:
        reason = "AI review is not configured (GEMINI_API_KEY)."
    else:
        try:
            review = await review_job_fit(
                llm, resume_text=bundle.resume.text, job=job, ats=ats, match=match,
                company=company,
            )  # fmt: skip
        except GenerationError as exc:
            reason = str(_llm_error(exc))
            logger.warning("job_fit.review_failed error=%s", type(exc).__name__)

    report = JobFitReport(
        fit_id=new_id(ArtifactKind.JOB_FIT),
        resume_id=resume_id,
        job=catalog.job_summary(job),
        ats=ats,
        match=match,
        review=review,
        review_unavailable_reason=reason,
        company=company,
        company_unavailable_reason=company_reason,
    )
    await _save(
        store, ArtifactKind.JOB_FIT, report.fit_id or "", report,
        owner_id=owner_id, resume_id=resume_id,
    )  # fmt: skip
    return report


# --- uploaded JDs and company context ------------------------------------------------


async def job_for_owner(store: WorkspaceStore, jd_id: str, owner_id: str | None) -> JobDescription:
    """Any posting the user may score: shared ones, or a JD *they* uploaded."""

    if jd_id.startswith(f"{ID_PREFIX[ArtifactKind.UPLOADED_JD]}_"):
        try:
            payload = await _load(store, ArtifactKind.UPLOADED_JD, jd_id, owner_id)
        except ArtifactNotFoundError as exc:
            raise workspace.JobNotFoundError("Job description not found.") from exc
        return JobDescription.model_validate(payload)
    return await workspace.get_job_or_404(jd_id)


async def upload_jd(
    store: WorkspaceStore,
    llm: StructuredLLM | None,
    *,
    owner_id: str | None,
    filename: str | None = None,
    content: bytes | None = None,
    text: str | None = None,
    title: str | None = None,
    company: str | None = None,
    location: str | None = None,
) -> UploadedJD:
    """Read a JD (text, PDF, DOCX or image), extract its requirements, store it."""

    warnings: list[str] = []
    fields: dict[str, str] = {}
    if content:
        kind, mime = jd_upload.sniff(filename or "", content)
        if kind is jd_upload.JDInputKind.IMAGE:
            if llm is None or not hasattr(llm, "generate_from_image"):
                raise LLMUnavailableError(
                    "Reading text from images needs Gemini (GEMINI_API_KEY). "
                    "Paste the text or upload a PDF/DOCX instead."
                )
            try:
                transcription = await llm.generate_from_image(
                    jd_upload.JDTranscription,
                    jd_upload.TRANSCRIBE_SYSTEM,
                    "Transcribe this job posting.",
                    jd_upload.image_data_url(content, mime),
                )
            except GenerationError as exc:
                raise _llm_error(exc) from exc
            if not transcription.is_job_posting:
                raise CareerInputError("That image does not look like a job posting.")
            raw = transcription.text
            fields = {
                key: value
                for key, value in (
                    ("title", transcription.title),
                    ("company", transcription.company),
                    ("location", transcription.location),
                )
                if value.strip()
            }
            warnings.append("Text was read from the image by AI; check that it looks right.")
        else:
            raw = jd_upload.document_text(kind, filename or "", content)
        read_as = kind.value
    elif text and text.strip():
        raw, read_as = text, "text"
    else:
        raise CareerInputError("Upload a file or paste the job description text.")

    cleaned = jd_upload.clean_text(raw)
    guessed = {**jd_upload.guess_fields(cleaned), **fields}
    final_title = (title or "").strip() or guessed.get("title") or "Uploaded job description"
    final_company = (company or "").strip() or guessed.get("company") or "Unknown company"
    if final_company == "Unknown company":
        warnings.append("Add the company name to compare against the company's other roles.")
    jd_id = new_id(ArtifactKind.UPLOADED_JD)
    job = build_job(
        job_id=jd_id,
        title=final_title,
        company=final_company,
        description=cleaned,
        taxonomy=load_taxonomy(),
        location=(location or "").strip() or guessed.get("location") or "Not specified",
        source="uploaded",
        family_profiles=family_profiles(),
        min_chars=jd_upload.MIN_JD_CHARS,
    )
    if job is None:
        raise CareerInputError(
            "No recognisable skills or role were found in that job description, so it "
            "cannot be scored. Check that the full posting was included."
        )
    await store.put_artifact(
        ArtifactKind.UPLOADED_JD, jd_id, job.model_dump(mode="json"),
        owner_id=owner_id, resume_id=None,
    )  # fmt: skip
    return UploadedJD(
        jd_id=jd_id,
        job=catalog.job_summary(job),
        read_as=read_as,  # type: ignore[arg-type]
        characters=len(cleaned),
        warnings=warnings,
    )


async def company_context(
    job: JobDescription, resume_skills: set[str], *, allow_search: bool
) -> tuple[CompanyProfile | None, str | None]:
    """What the company asks for across its other open roles, or why we can't say."""

    if job.source == "corpus" or job.company == "Unknown company":
        return None, None
    service = get_live_jobs()
    field = job.role_family.value.replace("_", " ")
    boards = service.boards
    listed = boards.find(job.company) if boards else None
    if boards is not None and listed is not None:
        try:
            profile = await boards.profile(
                listed, job.role_family, resume_skills, exclude_id=job.id, exclude_title=job.role
            )
        except BoardFetchError:
            return None, f"{listed.name}'s career page could not be reached right now."
        if profile.analyzed_roles == 0:
            return None, (
                f"{listed.name} lists {profile.open_roles} openings on its career page, but "
                f"none in {field} right now, so there is no company-wide pattern to compare."
            )
        return profile, None
    if allow_search and service.client is not None:
        result = await service.search(JobSearchRequest(text=f"{job.company} {field}", limit=10))
        wanted = normalize_company_name(job.company)
        others = [
            full
            for summary in result.jobs
            if result.source == "live"
            and summary.id != job.id
            and normalize_company_name(summary.company) == wanted
            and (full := await service.get(summary.id)) is not None
        ]
        if others:
            return company_profile(
                job.company, "job_search", others, resume_skills, open_roles=len(others)
            ), None
        return None, f"No other open {job.company} roles were found on job boards."
    return None, f"{job.company}'s career page is not in our company list yet."


async def get_job_fit(store: WorkspaceStore, fit_id: str, owner_id: str | None) -> JobFitReport:
    return JobFitReport.model_validate(await _load(store, ArtifactKind.JOB_FIT, fit_id, owner_id))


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
    targets = await resolve_targets(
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
