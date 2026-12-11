"""Resume upload, retrieval, and manual-correction endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile

from app.api.deps import get_owner_id, get_store, get_workspace_store
from app.intelligence.resume.validation import MAX_RESUME_BYTES
from app.schemas.api import ResumeBundle, ResumeCorrections
from app.services import workspace
from app.services.career import resume_for_owner
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/resumes", tags=["resumes"])

Owner = Annotated[str | None, Depends(get_owner_id)]


@router.post("", response_model=ResumeBundle, status_code=201)
async def upload_resume(
    file: Annotated[UploadFile, File()],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner: Owner,
) -> ResumeBundle:
    content = await file.read(MAX_RESUME_BYTES + 1)
    return await workspace.ingest_resume(
        store, file.filename or "", content, file.content_type, owner_id=owner
    )


@router.get("/{resume_id}", response_model=ResumeBundle)
async def get_resume(
    resume_id: str,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ResumeBundle:
    return await resume_for_owner(store, resume_id, owner)


@router.patch("/{resume_id}", response_model=ResumeBundle)
async def correct_resume(
    resume_id: str,
    corrections: ResumeCorrections,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ResumeBundle:
    await resume_for_owner(store, resume_id, owner)
    return await workspace.apply_resume_corrections(store, resume_id, corrections)
