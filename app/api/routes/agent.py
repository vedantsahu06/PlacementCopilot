"""Supervisor agent run, resume, and thread-state endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_agent_runtime, get_owner_id, get_store
from app.graph.runtime import AgentRuntime, AgentThreadNotFoundError
from app.schemas.agent import AgentResumeRequest, AgentRunRequest, AgentRunResponse
from app.services.career import resume_for_owner
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/agent", tags=["agent"])

Owner = Annotated[str | None, Depends(get_owner_id)]


@router.post("/runs", response_model=AgentRunResponse)
async def start_agent_run(
    payload: AgentRunRequest,
    runtime: Annotated[AgentRuntime, Depends(get_agent_runtime)],
    store: Annotated[WorkspaceStore, Depends(get_store)],
    owner: Owner,
) -> AgentRunResponse:
    if payload.resume_id:
        await resume_for_owner(store, payload.resume_id, owner)
    return await runtime.start(payload, owner)


@router.post("/threads/{thread_id}/resume", response_model=AgentRunResponse)
async def resume_agent_run(
    thread_id: str,
    payload: AgentResumeRequest,
    runtime: Annotated[AgentRuntime, Depends(get_agent_runtime)],
    owner: Owner,
) -> AgentRunResponse:
    return await runtime.resume(thread_id, payload, owner)


@router.get("/threads/{thread_id}", response_model=AgentRunResponse)
async def get_agent_run(
    thread_id: str,
    runtime: Annotated[AgentRuntime, Depends(get_agent_runtime)],
    owner: Owner,
) -> AgentRunResponse:
    response = await runtime.get(thread_id, owner)
    if response is None:
        raise AgentThreadNotFoundError("Agent thread not found.")
    return response
