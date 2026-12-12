"""Run every career agent for one resume and stream progress as NDJSON."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import LLMBudget, get_owner_id, get_workspace_store
from app.api.routes.jobs import optional_llm
from app.intelligence.generation.llm import StructuredLLM
from app.schemas.autopilot import AgentRunRequest
from app.services import career
from app.services.autopilot import run_career_agents
from app.services.storage import WorkspaceStore

router = APIRouter(prefix="/autopilot", tags=["agents"])


@router.post(
    "/runs",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/x-ndjson": {}}}},
    dependencies=[LLMBudget],
)
async def run_agents(
    payload: AgentRunRequest,
    store: Annotated[WorkspaceStore, Depends(get_workspace_store)],
    owner: Annotated[str | None, Depends(get_owner_id)],
    llm: Annotated[StructuredLLM | None, Depends(optional_llm)],
) -> StreamingResponse:
    """One line per event: ``{"type": "step", ...}`` while agents work, then
    ``{"type": "result", ...}`` with every artifact produced."""

    # Checked before streaming so a wrong or foreign resume ID is a normal 404.
    await career.resume_for_owner(store, payload.resume_id, owner)

    async def lines() -> AsyncIterator[str]:
        async for event in run_career_agents(store, llm, payload, owner):
            yield event.model_dump_json() + "\n"

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
