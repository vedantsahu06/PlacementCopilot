"""Deterministic ATS, match, and report read-back endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_owner_id, get_workspace_store
from app.schemas.api import ATSScoreRequest, MatchRequest
from app.schemas.ats import ATSReport
from app.schemas.match import MatchReport
from app.services import workspace
from app.services.career import resume_for_owner
from app.services.storage import WorkspaceStore

router = APIRouter(tags=["scoring"])

Owner = Annotated[str | None, Depends(get_owner_id)]


@router.post("/ats/score", response_model=ATSReport)
async def score_resume_ats(
    payload: ATSScoreRequest,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ATSReport:
    await resume_for_owner(store, payload.resume_id, owner)
    return await workspace.run_ats(
        store,
        payload.resume_id,
        payload.role_family,
        seniority=payload.seniority,
        jd_id=payload.jd_id,
    )


@router.post("/match", response_model=MatchReport)
async def match_resume(
    payload: MatchRequest,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> MatchReport:
    await resume_for_owner(store, payload.resume_id, owner)
    return await workspace.run_match(store, payload.resume_id, payload.jd_id)


@router.get("/ats/reports/{report_id}", response_model=ATSReport)
async def get_ats_report(
    report_id: str,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ATSReport:
    report = await workspace.get_ats_report(store, report_id)
    await _owned_report(store, report.resume_id, owner)
    return report


@router.get("/match/reports/{report_id}", response_model=MatchReport)
async def get_match_report(
    report_id: str,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> MatchReport:
    report = await workspace.get_match_report(store, report_id)
    await _owned_report(store, report.resume_id, owner)
    return report


async def _owned_report(store: WorkspaceStore, resume_id: str, owner: str | None) -> None:
    """Reports belong to whoever owns their resume; others get the same 404 as a
    missing report."""

    try:
        await resume_for_owner(store, resume_id, owner)
    except workspace.ResumeNotFoundError as exc:
        raise workspace.ReportNotFoundError("Report not found.") from exc
