"""Live job search and per-posting job fit (hybrid ATS)."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from app.api.deps import LLMBudget, get_owner_id, get_workspace_store
from app.intelligence.generation.llm import StructuredLLM
from app.intelligence.jd.upload import MAX_JD_BYTES
from app.schemas.api import JobSummary
from app.schemas.jobs import (
    JobFitReport,
    JobFitRequest,
    JobSearchRequest,
    JobSearchResult,
    UploadedJD,
)
from app.services import career, catalog, workspace
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/jobs", tags=["jobs"])

Store = Annotated[WorkspaceStore, Depends(get_workspace_store)]
Owner = Annotated[str | None, Depends(get_owner_id)]


def optional_llm(request: Request) -> StructuredLLM | None:
    return cast(StructuredLLM | None, getattr(request.app.state, "llm", None))


@router.post("/search", response_model=JobSearchResult)
async def search_jobs(payload: JobSearchRequest) -> JobSearchResult:
    return await career.search_jobs(payload)


@router.post("/fit", response_model=JobFitReport, dependencies=[LLMBudget])
async def job_fit(
    payload: JobFitRequest,
    store: Store,
    owner: Owner,
    llm: Annotated[StructuredLLM | None, Depends(optional_llm)],
) -> JobFitReport:
    return await career.job_fit(
        store,
        llm,
        owner_id=owner,
        resume_id=payload.resume_id,
        jd_id=payload.jd_id,
        include_review=payload.include_review,
    )


@router.post("/upload", response_model=UploadedJD, dependencies=[LLMBudget])
async def upload_jd(
    store: Store,
    owner: Owner,
    llm: Annotated[StructuredLLM | None, Depends(optional_llm)],
    file: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str | None, Form(max_length=40_000)] = None,
    title: Annotated[str | None, Form(max_length=120)] = None,
    company: Annotated[str | None, Form(max_length=120)] = None,
    location: Annotated[str | None, Form(max_length=80)] = None,
) -> UploadedJD:
    """A job description as a file (PDF, DOCX, PNG, JPG, WEBP, TXT) or pasted text.

    It is stored for this user only; pass the returned ``jd_id`` to ``/jobs/fit``.
    """

    content = await file.read(MAX_JD_BYTES + 1) if file is not None else None
    return await career.upload_jd(
        store, llm, owner_id=owner,
        filename=file.filename if file is not None else None,
        content=content, text=text, title=title, company=company, location=location,
    )  # fmt: skip


@router.get("/fit/{fit_id}", response_model=JobFitReport)
async def get_job_fit(fit_id: str, store: Store, owner: Owner) -> JobFitReport:
    return await career.get_job_fit(store, fit_id, owner)


@router.get("/{jd_id}", response_model=JobSummary)
async def get_job(jd_id: str) -> JobSummary:
    return catalog.job_summary(await workspace.get_job_or_404(jd_id))
