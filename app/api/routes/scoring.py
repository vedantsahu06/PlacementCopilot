"""Deterministic ATS and match scoring endpoints."""

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_store
from app.intelligence.scoring import score_ats, score_match
from app.schemas.api import ATSScoreRequest, MatchRequest, ResumeBundle
from app.schemas.ats import ATSReport
from app.schemas.jd import JobDescription
from app.schemas.match import MatchReport
from app.services.catalog import corpus_entries, get_job
from app.services.storage import WorkspaceStore

router = APIRouter(tags=["scoring"])


@router.post("/ats/score", response_model=ATSReport)
async def score_resume_ats(
    payload: ATSScoreRequest,
    store: Annotated[WorkspaceStore, Depends(get_store)],
) -> ATSReport:
    bundle = await _resume_or_404(store, payload.resume_id)
    targets = _ats_targets(payload)
    report = score_ats(
        bundle.parse,
        targets,
        target_role_family=payload.role_family,
        resume_id=payload.resume_id,
    )
    return await store.save_ats(report)


@router.post("/match", response_model=MatchReport)
async def match_resume(
    payload: MatchRequest,
    store: Annotated[WorkspaceStore, Depends(get_store)],
) -> MatchReport:
    bundle = await _resume_or_404(store, payload.resume_id)
    job = get_job(payload.jd_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job description not found.")
    report = score_match(bundle.parse, job, resume_id=payload.resume_id)
    return await store.save_match(report)


async def _resume_or_404(store: WorkspaceStore, resume_id: str) -> ResumeBundle:
    bundle = await store.get_resume(resume_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail="Resume not found.")
    return bundle


def _ats_targets(payload: ATSScoreRequest) -> Sequence[JobDescription]:
    if payload.jd_id is not None:
        job = get_job(payload.jd_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job description not found.")
        if job.role_family != payload.role_family:
            raise HTTPException(
                status_code=400,
                detail="The selected job does not belong to the requested role family.",
            )
        if payload.seniority is not None and job.seniority != payload.seniority:
            raise HTTPException(
                status_code=400,
                detail="The selected job does not match the requested seniority.",
            )
        return [job]

    targets = [
        entry
        for entry in corpus_entries()
        if entry.role_family == payload.role_family
        and (payload.seniority is None or entry.seniority == payload.seniority)
    ]
    if not targets:
        raise HTTPException(
            status_code=404,
            detail="No corpus entries match the requested role family and seniority.",
        )
    return targets
