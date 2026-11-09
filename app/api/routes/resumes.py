"""Resume upload, retrieval, and manual-correction endpoints."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import ValidationError

from app.api.deps import get_store
from app.intelligence.resume.parser import parse_resume_with_text
from app.intelligence.resume.validation import MAX_RESUME_BYTES
from app.schemas.api import ResumeBundle, ResumeCorrections, ResumeRecord
from app.services.resume_corrections import ResumeCorrectionError, apply_corrections
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post("", response_model=ResumeBundle, status_code=201)
async def upload_resume(
    file: Annotated[UploadFile, File()],
    store: Annotated[WorkspaceStore, Depends(get_store)],
) -> ResumeBundle:
    content = await file.read(MAX_RESUME_BYTES + 1)
    parsed = parse_resume_with_text(file.filename or "", content, file.content_type)

    resume_id = f"res_{uuid4().hex}"
    now = datetime.now(UTC)
    parse = parsed.parse.model_copy(update={"resume_id": resume_id})
    record = ResumeRecord(
        resume_id=resume_id,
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


@router.get("/{resume_id}", response_model=ResumeBundle)
async def get_resume(
    resume_id: str,
    store: Annotated[WorkspaceStore, Depends(get_store)],
) -> ResumeBundle:
    bundle = await store.get_resume(resume_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="Resume not found.")
    return bundle


@router.patch("/{resume_id}", response_model=ResumeBundle)
async def correct_resume(
    resume_id: str,
    corrections: ResumeCorrections,
    store: Annotated[WorkspaceStore, Depends(get_store)],
) -> ResumeBundle:
    bundle = await store.get_resume(resume_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="Resume not found.")

    try:
        corrected = apply_corrections(bundle.parse, corrections)
    except ResumeCorrectionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValidationError as exc:
        message = "; ".join(error["msg"] for error in exc.errors())
        raise HTTPException(status_code=422, detail=message) from exc

    updated = await store.add_parse(resume_id, corrected)
    if updated is None:
        raise HTTPException(status_code=404, detail="Resume not found.")
    return updated
