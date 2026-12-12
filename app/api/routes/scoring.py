"""Deterministic ATS, match, and report read-back endpoints.

Ownership is enforced by the workspace service: every call carries the caller's
``owner_id`` and a foreign resume or report is indistinguishable from a missing one.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_owner_id, get_workspace_store
from app.schemas.api import ATSScoreRequest, MatchRequest
from app.schemas.ats import ATSReport
from app.schemas.match import MatchReport
from app.services import workspace
from app.services.storage import WorkspaceStore

router = APIRouter(tags=["scoring"])

Owner = Annotated[str | None, Depends(get_owner_id)]


@router.post("/ats/score", response_model=ATSReport)
async def score_resume_ats(
    payload: ATSScoreRequest,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ATSReport:
    return await workspace.run_ats(
        store,
        payload.resume_id,
        payload.role_family,
        owner_id=owner,
        seniority=payload.seniority,
        jd_id=payload.jd_id,
    )


@router.post("/match", response_model=MatchReport)
async def match_resume(
    payload: MatchRequest,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> MatchReport:
    return await workspace.run_match(store, payload.resume_id, payload.jd_id, owner_id=owner)


@router.get("/ats/reports/{report_id}", response_model=ATSReport)
async def get_ats_report(
    report_id: str,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> ATSReport:
    return await workspace.get_ats_report(store, report_id, owner_id=owner)


@router.get("/match/reports/{report_id}", response_model=MatchReport)
async def get_match_report(
    report_id: str,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Owner,
) -> MatchReport:
    return await workspace.get_match_report(store, report_id, owner_id=owner)
