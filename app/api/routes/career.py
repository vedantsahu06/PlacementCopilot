"""Career endpoints: JD search, skill gaps, roadmaps, feedback, improvements, interviews."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import LLMBudget, get_llm, get_memory, get_owner_id, get_workspace_store
from app.intelligence.generation.llm import StructuredLLM
from app.schemas.career import (
    AnswerEvaluation,
    InterviewSession,
    InterviewSummary,
    ResumeFeedback,
    ResumeImprovement,
    Roadmap,
    RoadmapStatus,
)
from app.schemas.career_api import (
    FeedbackRequest,
    ImprovementDecision,
    ImprovementRequest,
    InterviewAnswerRequest,
    InterviewStartRequest,
    RoadmapRequest,
    RoadmapStatusRequest,
    SkillGapRequest,
)
from app.schemas.common import SchemaModel
from app.schemas.retrieval import JDQuery, RetrievalResult
from app.schemas.skill_gap import SkillGapReport
from app.services import career
from app.services.memory import UserMemory, record_finished_interview
from app.services.storage import WorkspaceStore

router = APIRouter(tags=["career"])

Store = Annotated[WorkspaceStore, Depends(get_workspace_store)]
Owner = Annotated[str | None, Depends(get_owner_id)]
LLM = Annotated[StructuredLLM, Depends(get_llm)]
Memory = Annotated[UserMemory, Depends(get_memory)]


class InterviewAnswerResponse(SchemaModel):
    evaluation: AnswerEvaluation
    session: InterviewSession


@router.post("/jds/search", response_model=RetrievalResult, dependencies=[LLMBudget])
async def search_jds(query: JDQuery, owner: Owner) -> RetrievalResult:
    return await career.retrieve_jds(query, owner_id=owner)


@router.post("/skill-gaps", response_model=SkillGapReport, dependencies=[LLMBudget])
async def create_skill_gap(payload: SkillGapRequest, store: Store, owner: Owner) -> SkillGapReport:
    return await career.run_skill_gap(
        store,
        payload.resume_id,
        owner_id=owner,
        role_family=payload.role_family,
        seniority=payload.seniority,
        jd_ids=payload.jd_ids,
        query=payload.query,
    )


@router.get("/skill-gaps/{report_id}", response_model=SkillGapReport)
async def read_skill_gap(report_id: str, store: Store, owner: Owner) -> SkillGapReport:
    return await career.get_skill_gap(store, report_id, owner)


@router.post("/roadmaps", response_model=Roadmap, dependencies=[LLMBudget])
async def create_roadmap(payload: RoadmapRequest, store: Store, owner: Owner, llm: LLM) -> Roadmap:
    return await career.create_roadmap(
        store,
        llm,
        owner_id=owner,
        resume_id=payload.resume_id,
        skill_gap_id=payload.skill_gap_id,
        role_family=payload.role_family,
        seniority=payload.seniority,
        weeks=payload.weeks,
        hours_per_week=payload.hours_per_week,
    )


@router.get("/roadmaps/{roadmap_id}", response_model=Roadmap)
async def read_roadmap(roadmap_id: str, store: Store, owner: Owner) -> Roadmap:
    return await career.get_roadmap(store, roadmap_id, owner)


@router.post("/roadmaps/{roadmap_id}/status", response_model=Roadmap)
async def update_roadmap_status(
    roadmap_id: str, payload: RoadmapStatusRequest, store: Store, owner: Owner, memory: Memory
) -> Roadmap:
    roadmap = await career.set_roadmap_status(store, roadmap_id, owner, payload.status)
    if payload.status is RoadmapStatus.ACCEPTED:
        await memory.update(owner, accepted_roadmap_id=roadmap_id)
    return roadmap


@router.post("/feedback", response_model=ResumeFeedback, dependencies=[LLMBudget])
async def create_feedback(
    payload: FeedbackRequest, store: Store, owner: Owner, llm: LLM
) -> ResumeFeedback:
    return await career.create_feedback(
        store,
        llm,
        owner_id=owner,
        resume_id=payload.resume_id,
        role_family=payload.role_family,
        seniority=payload.seniority,
    )


@router.post("/improvements", response_model=ResumeImprovement, dependencies=[LLMBudget])
async def propose_improvements(
    payload: ImprovementRequest, store: Store, owner: Owner, llm: LLM
) -> ResumeImprovement:
    return await career.propose_improvements(
        store,
        llm,
        owner_id=owner,
        resume_id=payload.resume_id,
        role_family=payload.role_family,
        limit=payload.limit,
    )


@router.get("/improvements/{improvement_id}", response_model=ResumeImprovement)
async def read_improvement(improvement_id: str, store: Store, owner: Owner) -> ResumeImprovement:
    return await career.get_improvement(store, improvement_id, owner)


@router.post("/improvements/{improvement_id}/decision", response_model=ResumeImprovement)
async def decide_improvement(
    improvement_id: str, payload: ImprovementDecision, store: Store, owner: Owner
) -> ResumeImprovement:
    return await career.decide_improvement(
        store,
        improvement_id,
        owner,
        approved=payload.approved,
        accepted_indexes=payload.accepted_indexes,
    )


@router.post("/interviews", response_model=InterviewSession, dependencies=[LLMBudget])
async def start_interview(
    payload: InterviewStartRequest, store: Store, owner: Owner, llm: LLM
) -> InterviewSession:
    return await career.start_interview(
        store,
        llm,
        owner_id=owner,
        resume_id=payload.resume_id,
        role_family=payload.role_family,
        seniority=payload.seniority,
        count=payload.count,
        categories=payload.categories,
        focus_skill_ids=payload.focus_skill_ids,
        jd_id=payload.jd_id,
    )


@router.get("/interviews", response_model=list[InterviewSummary])
async def list_interviews(
    store: Store,
    owner: Owner,
    resume_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[InterviewSummary]:
    """Your past mock interviews, newest first."""

    sessions = await career.list_interviews(store, owner, resume_id=resume_id, limit=limit)
    return [InterviewSummary.from_session(session) for session in sessions]


@router.get("/interviews/{session_id}", response_model=InterviewSession)
async def read_interview(session_id: str, store: Store, owner: Owner) -> InterviewSession:
    return await career.get_interview(store, session_id, owner)


@router.post(
    "/interviews/{session_id}/answers",
    response_model=InterviewAnswerResponse,
    dependencies=[LLMBudget],
)
async def answer_interview(
    session_id: str,
    payload: InterviewAnswerRequest,
    store: Store,
    owner: Owner,
    llm: LLM,
    memory: Memory,
) -> InterviewAnswerResponse:
    session, evaluation = await career.answer_interview(
        store,
        llm,
        owner_id=owner,
        session_id=session_id,
        question_id=payload.question_id,
        answer=payload.answer,
    )
    await record_finished_interview(memory, owner, session)
    return InterviewAnswerResponse(evaluation=evaluation, session=session)
