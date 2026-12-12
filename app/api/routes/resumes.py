"""Resume upload, listing, retrieval, and manual-correction endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile

from app.api.deps import (
    RateLimitedError,
    get_owner_id,
    get_workspace_store,
    llm_budget,
    require_user,
)
from app.config import get_settings
from app.intelligence.resume.validation import MAX_RESUME_BYTES
from app.schemas.api import ResumeBundle, ResumeCorrections, ResumeListItem
from app.services import workspace
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/resumes", tags=["resumes"])

Owner = Annotated[str | None, Depends(get_owner_id)]
User = Annotated[str, Depends(require_user)]
Store = Annotated[WorkspaceStore, Depends(get_workspace_store)]


@router.post("", response_model=ResumeBundle, status_code=201)
async def upload_resume(
    request: Request,
    file: Annotated[UploadFile, File()],
    store: Store,
    owner: Owner,
) -> ResumeBundle:
    content = await file.read(MAX_RESUME_BYTES + 1)
    return await workspace.ingest_resume(
        store,
        file.filename or "",
        content,
        file.content_type,
        owner_id=owner,
        assist=_parse_assist(request, owner),
    )


def _parse_assist(request: Request, owner: str | None) -> workspace.ParseAssist | None:
    settings = get_settings()
    llm = getattr(request.app.state, "llm", None)
    if not settings.parser_llm_fallback or llm is None:
        return None  # uploads never depend on Gemini being configured

    async def admit() -> bool:
        # Only a weak parse calls the model, so only then is the LLM budget charged.
        try:
            await llm_budget(request, owner)
        except RateLimitedError:
            return False
        return True

    return workspace.ParseAssist(llm=llm, threshold=settings.parser_llm_threshold, admit=admit)


@router.get("", response_model=list[ResumeListItem])
async def list_resumes(
    store: Store,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ResumeListItem]:
    """The signed-in user's resumes, newest first (metadata only, no text)."""

    bundles = await workspace.list_resumes(store, owner_id=user, limit=limit)
    return [ResumeListItem.from_bundle(bundle) for bundle in bundles]


@router.get("/{resume_id}", response_model=ResumeBundle)
async def get_resume(resume_id: str, store: Store, owner: Owner) -> ResumeBundle:
    return await workspace.get_resume_bundle(store, resume_id, owner_id=owner)


@router.patch("/{resume_id}", response_model=ResumeBundle)
async def correct_resume(
    resume_id: str,
    corrections: ResumeCorrections,
    store: Store,
    owner: Owner,
) -> ResumeBundle:
    return await workspace.apply_resume_corrections(store, resume_id, corrections, owner_id=owner)
