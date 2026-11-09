"""Role catalog, corpus job lists, and deterministic role insights."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.intelligence.scoring import build_role_insights
from app.schemas.api import JobSummary, RoleSummary
from app.schemas.common import RoleFamily, Seniority
from app.schemas.insights import RoleInsights
from app.services.catalog import corpus_entries, list_jobs, role_summaries

router = APIRouter(prefix="/roles", tags=["roles"])


@router.get("", response_model=list[RoleSummary])
async def list_roles() -> list[RoleSummary]:
    return list(role_summaries())


@router.get("/{family}/jobs", response_model=list[JobSummary])
async def list_family_jobs(
    family: RoleFamily,
    seniority: Annotated[Seniority | None, Query()] = None,
) -> list[JobSummary]:
    return list_jobs(family, seniority)


@router.get("/{family}/insights", response_model=RoleInsights)
async def role_insights(
    family: RoleFamily,
    top_n: int = Query(default=10, ge=1, le=50),
) -> RoleInsights:
    try:
        return build_role_insights(family, corpus_entries(), top_n=top_n)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
