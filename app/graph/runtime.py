"""Agent runtime lifecycle, checkpointing, and response mapping."""

import logging
from contextlib import ExitStack
from typing import Any, Literal
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.config import Settings
from app.graph.checkpointing import mongo_checkpointer
from app.graph.corrections import GeminiCorrectionDrafter
from app.graph.router import AutoRouter, GeminiRouter, RuleRouter, build_router
from app.graph.supervisor import build_supervisor_graph
from app.schemas.agent import (
    AgentArtifacts,
    AgentIntent,
    AgentInterrupt,
    AgentResumeRequest,
    AgentRunRequest,
    AgentRunResponse,
    AgentStatus,
    AgentToolResult,
)
from app.services.storage import WorkspaceStore

logger = logging.getLogger(__name__)

CheckpointBackend = Literal["mongodb", "memory"]
RouterBackend = Literal["auto", "rules", "gemini"]


class AgentRuntimeError(Exception):
    """A stable agent-thread failure that the API can translate."""

    status_code = 400
    code = "AGENT_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AgentThreadNotFoundError(AgentRuntimeError):
    status_code = 404
    code = "AGENT_THREAD_NOT_FOUND"


class AgentThreadAwaitingApprovalError(AgentRuntimeError):
    status_code = 409
    code = "AGENT_AWAITING_APPROVAL"


class AgentNotAwaitingApprovalError(AgentRuntimeError):
    status_code = 409
    code = "AGENT_NOT_AWAITING_APPROVAL"


class AgentRuntime:
    """Small wrapper around the compiled graph and its checkpointer."""

    def __init__(
        self,
        graph: Any,
        *,
        checkpoint_backend: CheckpointBackend,
        router_backend: RouterBackend,
        stack: ExitStack | None = None,
    ) -> None:
        self.graph = graph
        self.checkpoint_backend = checkpoint_backend
        self.router_backend = router_backend
        self._stack = stack

    async def start(
        self, request: AgentRunRequest, owner_id: str | None = None
    ) -> AgentRunResponse:
        thread_id = request.thread_id or f"thread_{uuid4().hex}"
        config = _config(thread_id, owner_id)

        existing = await self.graph.aget_state(config)
        if existing.values:
            if existing.interrupts:
                raise AgentThreadAwaitingApprovalError(
                    "This thread is waiting for approval. Resume it instead of starting a new turn."
                )

        initial = {
            "thread_id": thread_id,
            "message": request.message,
            "request_resume_id": request.resume_id,
            "request_jd_id": request.jd_id,
            "request_role_family": (
                request.role_family.value if request.role_family is not None else None
            ),
            "request_seniority": (
                request.seniority.value if request.seniority is not None else None
            ),
        }
        await self.graph.ainvoke(initial, config)
        return await self._response(thread_id, owner_id)

    async def resume(
        self, thread_id: str, request: AgentResumeRequest, owner_id: str | None = None
    ) -> AgentRunResponse:
        config = _config(thread_id, owner_id)
        snapshot = await self.graph.aget_state(config)
        if not snapshot.values:
            raise AgentThreadNotFoundError("Agent thread not found.")
        if not snapshot.interrupts:
            raise AgentNotAwaitingApprovalError("This agent thread is not waiting for approval.")

        await self.graph.ainvoke(
            Command(resume={"approved": request.approved, "note": request.note}),
            config,
        )
        return await self._response(thread_id, owner_id)

    async def get(self, thread_id: str, owner_id: str | None = None) -> AgentRunResponse | None:
        snapshot = await self.graph.aget_state(_config(thread_id, owner_id))
        if not snapshot.values:
            return None
        return _map_response(thread_id, snapshot)

    async def _response(self, thread_id: str, owner_id: str | None) -> AgentRunResponse:
        snapshot = await self.graph.aget_state(_config(thread_id, owner_id))
        if not snapshot.values:
            raise AgentThreadNotFoundError("Agent thread not found.")
        return _map_response(thread_id, snapshot)

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
            self._stack = None


def build_agent_runtime(settings: Settings, store: WorkspaceStore) -> AgentRuntime:
    stack = ExitStack()
    checkpoint_backend: CheckpointBackend = "memory"

    checkpointer: BaseCheckpointSaver
    if store.backend == "mongo" and settings.has_mongo:
        try:
            checkpointer = stack.enter_context(
                mongo_checkpointer(
                    settings.mongodb_uri or "",
                    settings.mongodb_db,
                    settings.agent_checkpoint_ttl_seconds,
                )
            )
            checkpoint_backend = "mongodb"
        except Exception:
            logger.exception("MongoDB checkpoint backend failed to initialize")
            stack.close()
            raise
    else:
        checkpointer = InMemorySaver()

    router = build_router(settings)
    drafter = GeminiCorrectionDrafter() if settings.has_gemini else None
    graph = build_supervisor_graph(
        store=store,
        router=router,
        drafter=drafter,
        checkpointer=checkpointer,
    )
    return AgentRuntime(
        graph,
        checkpoint_backend=checkpoint_backend,
        router_backend=_router_backend(router),
        stack=stack,
    )


def _router_backend(router: RuleRouter | GeminiRouter | AutoRouter) -> RouterBackend:
    if isinstance(router, AutoRouter):
        return "auto"
    if isinstance(router, GeminiRouter):
        return "gemini"
    return "rules"


def _config(thread_id: str, owner_id: str | None = None) -> dict[str, Any]:
    """Checkpoint key. Signed-in users' threads are namespaced by owner, so another user
    asking for the same thread_id sees "not found". Anonymous threads keep the bare ID."""

    key = f"{owner_id}::{thread_id}" if owner_id else thread_id
    return {"configurable": {"thread_id": key}}


def _map_response(thread_id: str, snapshot: Any) -> AgentRunResponse:
    values: dict[str, Any] = dict(snapshot.values or {})
    plan: dict[str, Any] = values.get("plan") or {}
    pending = snapshot.interrupts or ()
    interrupt_payload = pending[-1].value if pending else None

    if interrupt_payload is not None:
        status = AgentStatus.AWAITING_APPROVAL
        interrupt = _interrupt(interrupt_payload)
    else:
        status = _status(values.get("status"))
        interrupt = None

    intent_value = values.get("intent") or plan.get("intent")
    intent = AgentIntent(intent_value) if intent_value else None
    results: list[AgentToolResult] = []
    for item in values.get("results") or []:
        try:
            results.append(AgentToolResult.model_validate(item))
        except Exception:
            logger.warning("Skipping an invalid agent tool result", exc_info=True)

    artifacts = AgentArtifacts.model_validate(values.get("artifacts") or {})
    message = str(values.get("final_message") or "")
    if interrupt is not None and not message:
        message = interrupt.question

    return AgentRunResponse(
        thread_id=thread_id,
        status=status,
        intent=intent,
        message=message,
        resume_id=plan.get("resume_id") or values.get("request_resume_id"),
        jd_id=plan.get("jd_id") or values.get("request_jd_id"),
        results=results,
        interrupt=interrupt,
        artifacts=artifacts,
        errors=[str(error) for error in values.get("errors") or []],
    )


def _interrupt(payload: Any) -> AgentInterrupt | None:
    if not isinstance(payload, dict):
        return None
    try:
        return AgentInterrupt.model_validate(payload)
    except Exception:
        logger.warning("Ignoring an invalid interrupt payload", exc_info=True)
        return None


def _status(value: Any) -> AgentStatus:
    try:
        return AgentStatus(value)
    except ValueError:
        return AgentStatus.FAILED
