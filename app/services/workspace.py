"""Workspace operations shared by REST routes and agent tools.

Keeping these functions here prevents the HTTP layer and the agents from drifting into
two different implementations of the same business rules.

Authorization lives here, at the data boundary: every function that reads or writes a
resume or a report takes the caller's ``owner_id`` (keyword-only, no default) and
checks it against the stored owner. A resume or report that exists but belongs to
someone else raises the same ``NotFound`` error as one that does not exist, so IDs are
not an oracle. ``owner_id=None`` is the anonymous owner: it reaches only anonymous
resumes, never a signed-in user's.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import ValidationError

from app.intelligence.generation.llm import GenerationError, StructuredLLM
from app.intelligence.generation.parse_assist import assist_parse, needs_assist
from app.intelligence.resume.parser import parse_resume_with_text
from app.intelligence.scoring import build_role_insights, score_ats, score_match
from app.metrics import metrics
from app.schemas.api import JobSummary, ResumeBundle, ResumeCorrections, ResumeRecord, RoleSummary
from app.schemas.ats import ATSReport
from app.schemas.common import RoleFamily, Seniority
from app.schemas.insights import RoleInsights
from app.schemas.jd import JobDescription
from app.schemas.match import MatchReport
from app.schemas.resume import ResumeParse
from app.services import catalog
from app.services.live_jobs import get_live_jobs
from app.services.resume_corrections import ResumeCorrectionError, apply_corrections
from app.services.storage import WorkspaceStore

logger = logging.getLogger(__name__)


class WorkspaceError(Exception):
    """A domain failure that the API translates into a stable HTTP response."""

    status_code = 400
    code = "WORKSPACE_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ResumeNotFoundError(WorkspaceError):
    status_code = 404
    code = "RESUME_NOT_FOUND"


class JobNotFoundError(WorkspaceError):
    status_code = 404
    code = "JOB_NOT_FOUND"


class RoleFamilyNotFoundError(WorkspaceError):
    status_code = 404
    code = "ROLE_FAMILY_NOT_FOUND"


class TargetMismatchError(WorkspaceError):
    status_code = 400
    code = "TARGET_MISMATCH"


class InvalidCorrectionError(WorkspaceError):
    status_code = 422
    code = "INVALID_CORRECTION"


class ReportNotFoundError(WorkspaceError):
    status_code = 404
    code = "REPORT_NOT_FOUND"


async def ingest_resume(
    store: WorkspaceStore,
    filename: str,
    content: bytes,
    mime_type: str | None = None,
    *,
    owner_id: str | None,
    assist: "ParseAssist | None" = None,
) -> ResumeBundle:
    """Validate, extract, deterministically parse, and store one upload.

    Raw file bytes are never persisted: only metadata, hashes, and extracted text.
    With ``assist``, a low-confidence parse gets gap-filling help from the LLM.
    """

    # pypdf/python-docx parsing is CPU-bound; keep it off the event loop.
    parsed = await asyncio.to_thread(parse_resume_with_text, filename, content, mime_type)
    resume_id = f"res_{uuid4().hex}"
    now = datetime.now(UTC)
    parse = parsed.parse
    if assist is not None:
        parse = await _assisted(parse, parsed.text, assist)
    parse = parse.model_copy(update={"resume_id": resume_id})
    record = ResumeRecord(
        resume_id=resume_id,
        owner_id=owner_id,
        filename=parsed.upload.filename,
        file_type=parsed.upload.file_type,
        size_bytes=parsed.upload.size_bytes,
        sha256=parsed.upload.sha256,
        text_hash=parse.text_hash,
        page_count=parse.page_count,
        text=parsed.text,
        created_at=now,
        updated_at=now,
    )
    return await store.create_resume(record, parse)


@dataclass(frozen=True)
class ParseAssist:
    """LLM fallback for weak parses. ``admit`` charges the caller's LLM budget and
    returns False when it is spent, in which case the deterministic parse is kept."""

    llm: StructuredLLM
    threshold: float
    admit: Callable[[], Awaitable[bool]]


async def _assisted(parse: ResumeParse, text: str, assist: ParseAssist) -> ResumeParse:
    if not needs_assist(parse, assist.threshold):
        return parse
    if not await assist.admit():
        logger.info("parse_assist.skipped reason=budget")
        metrics.inc("parse_assist_total", outcome="skipped_budget")
        return parse
    try:
        outcome = await assist_parse(assist.llm, parse, text)
    except GenerationError as exc:
        logger.warning("parse_assist.failed reason=%s", type(exc).__name__)
        metrics.inc("parse_assist_total", outcome="model_error")
        return parse
    except Exception:
        # Optional enrichment: an unexpected failure must not lose the upload.
        logger.exception("parse_assist.error")
        metrics.inc("parse_assist_total", outcome="error")
        return parse
    metrics.inc("parse_assist_total", outcome="filled" if outcome.filled else "nothing_grounded")
    logger.info(
        "parse_assist.done filled=%s dropped=%s confidence=%.2f",
        ",".join(outcome.filled) or "-",
        outcome.dropped,
        parse.confidence,
    )
    return outcome.parse


async def get_resume_bundle(
    store: WorkspaceStore, resume_id: str, *, owner_id: str | None
) -> ResumeBundle:
    """The resume, if it exists and belongs to ``owner_id``; otherwise a 404."""

    bundle = await store.get_resume(resume_id)
    if bundle is None or bundle.resume.owner_id != owner_id:
        raise ResumeNotFoundError("Resume not found.")
    return bundle


async def list_resumes(
    store: WorkspaceStore, *, owner_id: str, limit: int = 50
) -> list[ResumeBundle]:
    """A signed-in user's resumes, newest first. Anonymous users have no listing."""

    return await store.list_resumes(owner_id, limit=limit)


def list_roles() -> list[RoleSummary]:
    return list(catalog.role_summaries())


def list_family_jobs(
    role_family: RoleFamily,
    seniority: Seniority | None = None,
) -> list[JobSummary]:
    return catalog.list_jobs(role_family, seniority)


def get_family_insights(role_family: RoleFamily, top_n: int = 10) -> RoleInsights:
    try:
        return build_role_insights(role_family, catalog.corpus_entries(), top_n=top_n)
    except ValueError as exc:
        raise RoleFamilyNotFoundError(str(exc)) from exc


async def get_job_or_404(jd_id: str) -> JobDescription:
    """A curated posting, or a live posting fetched by an earlier search."""

    job = await get_live_jobs().get(jd_id)
    if job is None:
        raise JobNotFoundError("Job description not found. Live postings expire; search again.")
    return job


async def select_ats_targets(
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    jd_id: str | None = None,
) -> Sequence[JobDescription]:
    if jd_id is not None:
        job = await get_job_or_404(jd_id)
        if job.source != "corpus":
            # Live postings carry an inferred family; the posting itself is the target.
            return [job]
        if job.role_family != role_family:
            raise TargetMismatchError(
                "The selected job does not belong to the requested role family."
            )
        if seniority is not None and job.seniority != seniority:
            raise TargetMismatchError("The selected job does not match the requested seniority.")
        return [job]

    targets = [
        entry
        for entry in catalog.corpus_entries()
        if entry.role_family == role_family and (seniority is None or entry.seniority == seniority)
    ]
    if not targets:
        raise RoleFamilyNotFoundError(
            "No corpus entries match the requested role family and seniority."
        )
    return targets


async def run_ats(
    store: WorkspaceStore,
    resume_id: str,
    role_family: RoleFamily,
    *,
    owner_id: str | None,
    seniority: Seniority | None = None,
    jd_id: str | None = None,
    job: JobDescription | None = None,
) -> ATSReport:
    """``job`` scores one posting already loaded by the caller (e.g. an uploaded JD)."""

    bundle = await get_resume_bundle(store, resume_id, owner_id=owner_id)
    targets = (
        [job] if job is not None
        else await select_ats_targets(role_family, seniority=seniority, jd_id=jd_id)
    )  # fmt: skip
    if len(targets) == 1 and targets[0].source != "corpus":
        role_family = targets[0].role_family
    report = score_ats(
        bundle.parse,
        targets,
        target_role_family=role_family,
        resume_id=resume_id,
    )
    return await store.save_ats(report)


async def run_match(
    store: WorkspaceStore,
    resume_id: str,
    jd_id: str,
    *,
    owner_id: str | None,
    job: JobDescription | None = None,
) -> MatchReport:
    bundle = await get_resume_bundle(store, resume_id, owner_id=owner_id)
    job = job or await get_job_or_404(jd_id)
    report = score_match(bundle.parse, job, resume_id=resume_id)
    return await store.save_match(report)


async def apply_resume_corrections(
    store: WorkspaceStore,
    resume_id: str,
    corrections: ResumeCorrections,
    *,
    owner_id: str | None,
) -> ResumeBundle:
    bundle = await get_resume_bundle(store, resume_id, owner_id=owner_id)
    try:
        corrected = apply_corrections(bundle.parse, corrections)
    except ResumeCorrectionError as exc:
        raise InvalidCorrectionError(str(exc)) from exc
    except ValidationError as exc:
        message = "; ".join(error["msg"] for error in exc.errors())
        raise InvalidCorrectionError(message) from exc

    updated = await store.add_parse(resume_id, corrected)
    if updated is None:
        raise ResumeNotFoundError("Resume not found.")
    return updated


async def get_ats_report(
    store: WorkspaceStore, report_id: str, *, owner_id: str | None
) -> ATSReport:
    report = await store.get_ats(report_id)
    if report is None or not await _owns_resume(store, report.resume_id, owner_id):
        raise ReportNotFoundError("ATS report not found.")
    return report


async def get_match_report(
    store: WorkspaceStore, report_id: str, *, owner_id: str | None
) -> MatchReport:
    report = await store.get_match(report_id)
    if report is None or not await _owns_resume(store, report.resume_id, owner_id):
        raise ReportNotFoundError("Match report not found.")
    return report


async def _owns_resume(store: WorkspaceStore, resume_id: str | None, owner_id: str | None) -> bool:
    """Reports belong to whoever owns the resume they were computed for."""

    if not resume_id:
        return False
    bundle = await store.get_resume(resume_id)
    return bundle is not None and bundle.resume.owner_id == owner_id
