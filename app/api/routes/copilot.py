"""LLM copilot chat: multi-agent conversation with approval-gated actions and memory."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import LLMBudget, get_owner_id
from app.copilot.runtime import CopilotRuntime
from app.schemas.copilot import (
    CopilotChatRequest,
    CopilotHistory,
    CopilotResumeRequest,
    CopilotTurn,
)

router = APIRouter(tags=["copilot"])

Owner = Annotated[str | None, Depends(get_owner_id)]


def get_copilot(request: Request) -> CopilotRuntime:
    runtime = getattr(request.app.state, "copilot", None)
    if runtime is None:
        raise HTTPException(
            status_code=503,
            detail="The AI copilot is not configured. Set GEMINI_API_KEY to enable it.",
        )
    return runtime


Copilot = Annotated[CopilotRuntime, Depends(get_copilot)]


@router.post("/copilot/chat", response_model=CopilotTurn, dependencies=[LLMBudget])
async def chat(payload: CopilotChatRequest, copilot: Copilot, owner: Owner) -> CopilotTurn:
    return await copilot.chat(payload, owner)


@router.post(
    "/copilot/threads/{thread_id}/decisions", response_model=CopilotTurn, dependencies=[LLMBudget]
)
async def decide(
    thread_id: str, payload: CopilotResumeRequest, copilot: Copilot, owner: Owner
) -> CopilotTurn:
    return await copilot.resume(thread_id, payload, owner)


@router.get("/copilot/threads/{thread_id}", response_model=CopilotHistory)
async def history(thread_id: str, copilot: Copilot, owner: Owner) -> CopilotHistory:
    return await copilot.history(thread_id, owner)
