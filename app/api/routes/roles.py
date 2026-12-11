"""Role catalog, corpus job lists, and deterministic role insights."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.schemas.api import JobSummary, RoleSummary
from app.schemas.common import RoleFamily, Seniority
from app.schemas.insights import RoleInsights
from app.services import workspace

router = APIRouter(prefix="/roles", tags=["roles"])


@router.get("", response_model=list[RoleSummary])
async def list_roles() -> list[RoleSummary]:
    return workspace.list_roles()


@router.get("/{family}/jobs", response_model=list[JobSummary])
async def list_family_jobs(
    family: RoleFamily,
    seniority: Annotated[Seniority | None, Query()] = None,
) -> list[JobSummary]:
    return workspace.list_family_jobs(family, seniority)


@router.get("/{family}/insights", response_model=RoleInsights)
async def role_insights(
    family: RoleFamily,
    top_n: int = Query(default=10, ge=1, le=50),
) -> RoleInsights:
    return workspace.get_family_insights(family, top_n=top_n)
