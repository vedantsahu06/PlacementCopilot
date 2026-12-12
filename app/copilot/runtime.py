"""Copilot runtime: threads, approvals, memory loading, and response mapping.

Thread isolation: the checkpoint key is ``<owner>::<thread_id>``, so a thread ID
taken from another user resolves to an empty thread rather than their history.
Anonymous threads rely on unguessable random IDs.
"""

import json
import logging
import time
from contextlib import ExitStack
from typing import Any
from uuid import uuid4

from google.genai.errors import APIError as GenAIError
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.config import Settings
from app.copilot.agents import (
    NOTICES,
    SUPERVISOR_RECURSION_LIMIT,
    CopilotMode,
    ModelFactory,
    build_copilot_graph,
)
from app.copilot.checkpointing import mongo_checkpointer
from app.copilot.context import CopilotContext
from app.copilot.errors import CopilotError, CopilotThreadNotFoundError
from app.db.repositories.artifact_repository import ArtifactKind
from app.intelligence.generation.llm import StructuredLLM, is_rate_limit
from app.metrics import metrics
from app.schemas.copilot import (
    ApprovalChange,
    ApprovalPreview,
    ChatMessage,
    CopilotChatRequest,
    CopilotHistory,
    CopilotResumeRequest,
    CopilotStatus,
    CopilotTurn,
    PendingApproval,
    TraceStep,
)
from app.services import career
from app.services.gemini import get_chat_model
from app.services.memory import UserMemory, open_user_memory
from app.services.storage import WorkspaceStore
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)


class CopilotAwaitingApprovalError(CopilotError):
    status_code = 409
    code = "COPILOT_AWAITING_APPROVAL"


class CopilotNotAwaitingApprovalError(CopilotError):
    status_code = 409
    code = "COPILOT_NOT_AWAITING_APPROVAL"


class CopilotUnavailableError(CopilotError):
    status_code = 503
    code = "LLM_UNAVAILABLE"


class CopilotRateLimitedError(CopilotUnavailableError):
    status_code = 429
    code = "LLM_RATE_LIMITED"


class CopilotRuntime:
    def __init__(
        self,
        graph: Any,
        *,
        store: WorkspaceStore,
        llm: StructuredLLM,
        memory: UserMemory,
        mode: CopilotMode,
        stack: ExitStack | None = None,
    ) -> None:
        self.graph = graph
        self.store = store
        self.llm = llm
        self.memory = memory
        self.mode = mode
        self._stack = stack

    # --- public API ---------------------------------------------------------------

    async def chat(self, request: CopilotChatRequest, owner_id: str | None) -> CopilotTurn:
        thread_id = request.thread_id or f"chat_{uuid4().hex}"
        config = self._config(owner_id, thread_id)
        snapshot = await self.graph.aget_state(config)
        if snapshot.interrupts:
            raise CopilotAwaitingApprovalError(
                "This conversation is waiting for your approval. Approve or reject first."
            )
        previous = dict(snapshot.values or {})
        resume_id = request.resume_id or previous.get("resume_id")
        if request.resume_id:
            # Validate ownership up front instead of failing inside a tool.
            await career.resume_for_owner(self.store, request.resume_id, owner_id)

        context = await self._context(owner_id, resume_id)
        before = len(previous.get("messages") or [])
        started = time.perf_counter()
        await self._invoke(
            {"messages": [HumanMessage(content=request.message)], "resume_id": resume_id},
            config,
            context,
        )
        turn = await self._turn(config, thread_id, before, owner_id)
        logger.info(
            "copilot.chat thread=%s mode=%s status=%s tools=%s latency_ms=%.0f",
            thread_id,
            self.mode,
            turn.status.value,
            [step.tool for step in turn.trace],
            (time.perf_counter() - started) * 1000,
        )
        return turn

    async def resume(
        self, thread_id: str, request: CopilotResumeRequest, owner_id: str | None
    ) -> CopilotTurn:
        config = self._config(owner_id, thread_id)
        snapshot = await self.graph.aget_state(config)
        if not snapshot.values:
            raise CopilotThreadNotFoundError("Conversation not found.")
        pending = {item.id for item in snapshot.interrupts}
        if not pending:
            raise CopilotNotAwaitingApprovalError("Nothing is waiting for approval.")
        answers: dict[str, Any] = {}
        for decision in request.decisions:
            if decision.interrupt_id not in pending:
                raise CopilotNotAwaitingApprovalError(
                    f"Unknown approval {decision.interrupt_id!r}."
                )
            answer: dict[str, Any] = {"type": decision.decision}
            if decision.decision == "reject" and decision.message:
                answer["message"] = decision.message
            answers[decision.interrupt_id] = answer
        missing = pending - set(answers)
        if missing:
            raise CopilotNotAwaitingApprovalError(
                f"Decide every pending approval; missing {sorted(missing)}."
            )

        context = await self._context(owner_id, snapshot.values.get("resume_id"))
        before = len(snapshot.values.get("messages") or [])
        logger.info(
            "copilot.approval thread=%s decisions=%s",
            thread_id,
            sorted(answer["type"] for answer in answers.values()),
        )
        for answer in answers.values():
            metrics.inc("copilot_approvals_total", decision=str(answer["type"]))
        await self._invoke(Command(resume=answers), config, context)
        return await self._turn(config, thread_id, before, owner_id)

    async def history(self, thread_id: str, owner_id: str | None) -> CopilotHistory:
        snapshot = await self.graph.aget_state(self._config(owner_id, thread_id))
        if not snapshot.values:
            raise CopilotThreadNotFoundError("Conversation not found.")
        messages: list[ChatMessage] = []
        for message in snapshot.values.get("messages") or []:
            if isinstance(message, HumanMessage):
                messages.append(ChatMessage(role="user", content=message.text))
            elif isinstance(message, AIMessage) and message.text and not message.tool_calls:
                messages.append(ChatMessage(role="assistant", content=message.text))
        return CopilotHistory(
            thread_id=thread_id,
            resume_id=snapshot.values.get("resume_id"),
            messages=messages,
            pending_approvals=await self._with_previews(_pending(snapshot), owner_id),
        )

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
            self._stack = None

    # --- internals ----------------------------------------------------------------

    async def _invoke(self, payload: Any, config: dict[str, Any], context: Any) -> None:
        try:
            await self.graph.ainvoke(payload, config=config, context=context)
        except GraphRecursionError:
            # Backstop only: model/tool call limits normally end the run first. The turn
            # is reported as failed from the checkpointed state.
            logger.warning("copilot.recursion_limit thread=%s", config["configurable"])
        except (ModelError, GenAIError) as exc:
            if is_rate_limit(exc):
                logger.warning("copilot.rate_limited error=%s", type(exc).__name__)
                metrics.inc("model_errors_total", kind="rate_limited")
                raise CopilotRateLimitedError(
                    "The AI service is over its usage quota. Please try again later."
                ) from exc
            logger.warning("copilot.model_error error=%s", type(exc).__name__)
            metrics.inc("model_errors_total", kind="unavailable")
            raise CopilotUnavailableError(
                "The AI service is temporarily unavailable. Please try again."
            ) from exc

    @staticmethod
    def _config(owner_id: str | None, thread_id: str) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": f"{owner_id or 'anon'}::{thread_id}"},
            "recursion_limit": SUPERVISOR_RECURSION_LIMIT,
        }

    async def _context(self, owner_id: str | None, resume_id: str | None) -> CopilotContext:
        profile = await self.memory.get(owner_id)
        return CopilotContext(
            store=self.store,
            llm=self.llm,
            memory=self.memory,
            owner_id=owner_id,
            resume_id=resume_id,
            profile=profile,
        )

    async def _turn(
        self, config: dict[str, Any], thread_id: str, before: int, owner_id: str | None
    ) -> CopilotTurn:
        snapshot = await self.graph.aget_state(config)
        messages = list(snapshot.values.get("messages") or [])[before:]
        trace, artifacts = _trace(messages)
        pending = await self._with_previews(_pending(snapshot), owner_id)
        final = next(
            (
                m.text
                for m in reversed(messages)
                if isinstance(m, AIMessage) and m.text and not m.tool_calls
            ),
            "",
        )
        if pending:
            status = CopilotStatus.AWAITING_APPROVAL
            final = final or "I need your approval before making this change."
        elif final:
            status = CopilotStatus.COMPLETED
        else:
            status = CopilotStatus.FAILED
            final = "I couldn't finish that request. Please try again or rephrase it."
        metrics.inc("copilot_turns_total", status=status.value, mode=self.mode)
        notices = list(dict.fromkeys(str(n) for n in artifacts.pop(NOTICES, [])))
        return CopilotTurn(
            thread_id=thread_id,
            status=status,
            message=final,
            trace=trace,
            artifacts=artifacts,
            notices=notices,
            pending_approvals=pending,
            mode=self.mode,
        )

    async def _with_previews(
        self, approvals: list[PendingApproval], owner_id: str | None
    ) -> list[PendingApproval]:
        return [
            item.model_copy(update={"preview": await approval_preview(self.store, item, owner_id)})
            for item in approvals
        ]


async def approval_preview(
    store: WorkspaceStore, approval: PendingApproval, owner_id: str | None
) -> ApprovalPreview | None:
    """Build the before/after view from stored data, owner-scoped.

    The model only supplies an ID; what the user sees is read from storage, so a
    confused or manipulated model cannot misdescribe the change it asks to make.
    """

    args = approval.args
    try:
        if approval.tool == "apply_resume_improvements":
            improvement = await career.get_improvement(
                store, str(args.get("improvement_id") or ""), owner_id
            )
            indexes = args.get("accepted_indexes")
            chosen = list(enumerate(improvement.rewrites))
            if isinstance(indexes, list):
                wanted = {i for i in indexes if isinstance(i, int)}
                chosen = [(i, r) for i, r in chosen if i in wanted]
            notes = [f"Creates resume version {improvement.base_parse_version + 1}+; "
                     "earlier versions are kept."]  # fmt: skip
            if improvement.status.value != "proposed":
                notes.insert(0, f"This proposal is already {improvement.status.value}.")
            if any(r.needs_metric for _, r in chosen):
                notes.append("Some rewrites contain placeholders like [X]; fill them in on "
                             "the Review screen.")  # fmt: skip
            return ApprovalPreview(
                title=f"Apply {len(chosen)} resume rewrite(s)",
                changes=[
                    ApprovalChange(
                        label=f"#{i} {r.entry_label}", before=r.original, after=r.rewritten
                    )
                    for i, r in chosen
                ],  # fmt: skip
                notes=notes,
            )
        if approval.tool == "accept_roadmap":
            roadmap = await career.get_roadmap(store, str(args.get("roadmap_id") or ""), owner_id)
            current = [
                item
                for item in await store.list_artifacts(
                    ArtifactKind.ROADMAP, owner_id=owner_id, resume_id=roadmap.resume_id, limit=50
                )
                if item.get("status") == "accepted" and item.get("roadmap_id") != roadmap.roadmap_id
            ]
            before = (
                f"Roadmap v{current[0].get('version')} ({current[0].get('weeks')} weeks)"
                if current
                else "No active roadmap"
            )
            return ApprovalPreview(
                title="Make this roadmap your active plan",
                changes=[
                    ApprovalChange(
                        label="Active roadmap",
                        before=before,
                        after=(
                            f"Roadmap v{roadmap.version}: {roadmap.weeks} weeks, "
                            f"{roadmap.hours_per_week:g} h/week, {len(roadmap.items)} skills"
                        ),
                    )
                ],
                notes=(
                    ["The current active roadmap will be marked superseded."] if current else []
                ),
            )
    except WorkspaceError:
        return ApprovalPreview(
            title="Nothing to change",
            notes=["The item this approval refers to was not found, so approving will fail."],
        )
    return None


def _trace(messages: list[Any]) -> tuple[list[TraceStep], dict[str, Any]]:
    trace: list[TraceStep] = []
    artifacts: dict[str, Any] = {}
    for message in messages:
        if isinstance(message, AIMessage):
            trace.extend(TraceStep(tool=call["name"]) for call in message.tool_calls)
        elif isinstance(message, ToolMessage):
            try:
                payload = json.loads(message.text)
            except (TypeError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            for key, value in (payload.get("artifacts") or {}).items():
                if key == NOTICES and isinstance(value, list):
                    artifacts.setdefault(NOTICES, []).extend(value)
                elif value:
                    artifacts[key] = value
            if isinstance(payload.get("user_notice"), str) and payload["user_notice"]:
                artifacts.setdefault(NOTICES, []).append(payload["user_notice"])
            steps = payload.get("steps")
            if isinstance(steps, list):
                for step in reversed(trace):
                    if step.tool == message.name:
                        step.specialist_steps = [str(s) for s in steps]
                        break
    return trace, artifacts


def _pending(snapshot: Any) -> list[PendingApproval]:
    approvals: list[PendingApproval] = []
    for item in snapshot.interrupts or ():
        value = item.value if isinstance(item.value, dict) else {}
        approvals.append(
            PendingApproval(
                interrupt_id=item.id,
                tool=str(value.get("name") or value.get("action_name") or "unknown"),
                args=value.get("args") or {},
                description=str(value.get("description") or ""),
            )
        )
    return approvals


def _gemini_factories(settings: Settings) -> tuple[ModelFactory, ModelFactory | None]:
    """Agents route with the lite model; the full model is the fallback (and vice versa
    when COPILOT_MODEL is set to the full model)."""

    primary = settings.copilot_model or settings.gemini_lite_model
    fallback = (
        settings.gemini_model if primary != settings.gemini_model else (settings.gemini_lite_model)
    )

    def make(name: str) -> ModelFactory:
        def factory(role: str) -> Any:
            return get_chat_model(model=name, temperature=0.1, max_output_tokens=4096)

        return factory

    return make(primary), (make(fallback) if fallback != primary else None)


def build_copilot_runtime(
    settings: Settings,
    store: WorkspaceStore,
    llm: StructuredLLM,
    *,
    memory: UserMemory | None = None,
    model_factory: ModelFactory | None = None,
) -> CopilotRuntime:
    stack = ExitStack()
    checkpointer: BaseCheckpointSaver
    if store.backend == "mongo" and settings.mongodb_uri:
        checkpointer = stack.enter_context(
            mongo_checkpointer(
                settings.mongodb_uri,
                settings.mongodb_db,
                settings.agent_checkpoint_ttl_seconds,
            )
        )
    else:
        checkpointer = InMemorySaver()
    if memory is None:
        memory = open_user_memory(settings, store.backend, stack)

    if model_factory is None:
        model_factory, fallback_factory = _gemini_factories(settings)
    else:
        fallback_factory = None
    graph = build_copilot_graph(
        mode=settings.copilot_mode,
        model_factory=model_factory,
        fallback_factory=fallback_factory,
        checkpointer=checkpointer,
    )
    return CopilotRuntime(
        graph,
        store=store,
        llm=llm,
        memory=memory,
        mode=settings.copilot_mode,
        stack=stack,
    )
