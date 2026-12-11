"""Bounded supervisor graph for Phase 2.

The graph has one fixed path per intent:
    intake -> route -> execute -> (approval -> apply) -> compose

Only correction changes pause for human approval. ATS and match reports persist
immediately because they are deterministic, read-only analyses.
"""

import logging
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graph.corrections import CorrectionDrafter, CorrectionDraftError
from app.graph.router import RoutingInput, SupervisorRouter
from app.graph.state import AgentState
from app.graph.tools import AgentToolError, NoCorrectionChanges, build_tools
from app.schemas.agent import (
    AgentAction,
    AgentIntent,
    AgentPlan,
    AgentResultStatus,
    AgentStatus,
    AgentToolResult,
)
from app.schemas.common import RoleFamily, Seniority
from app.services.storage import WorkspaceStore
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)

_TOOL_FOR_INTENT: dict[AgentIntent, AgentAction] = {
    AgentIntent.REVIEW_RESUME: AgentAction.REVIEW_RESUME,
    AgentIntent.ATS_SCORE: AgentAction.ATS_SCORE,
    AgentIntent.MATCH_JOB: AgentAction.MATCH_JOB,
    AgentIntent.ROLE_INSIGHTS: AgentAction.ROLE_INSIGHTS,
    AgentIntent.CORRECT_RESUME: AgentAction.DRAFT_CORRECTIONS,
}


def build_supervisor_graph(
    *,
    store: WorkspaceStore,
    router: SupervisorRouter,
    drafter: CorrectionDrafter | None,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """Compile the supervisor with its fixed tool registry."""

    tools = build_tools(store, drafter)

    async def intake(state: AgentState) -> dict[str, Any]:
        return {
            "messages": [HumanMessage(content=state.get("message", ""))],
            "results": [],
            "artifacts": {},
            "errors": [],
            "plan": {},
            "intent": None,
            "approval": None,
            "approval_id": None,
            "pending_action": None,
            "pending_corrections": None,
            "pending_diff": None,
            "pending_proposal": None,
            "final_message": "",
            "status": AgentStatus.RUNNING.value,
        }

    async def route(state: AgentState) -> dict[str, Any]:
        routing = RoutingInput(
            message=state.get("message", ""),
            resume_id=state.get("request_resume_id"),
            jd_id=state.get("request_jd_id"),
            role_family=_role_family(state.get("request_role_family")),
            seniority=_seniority(state.get("request_seniority")),
        )
        try:
            plan = await router.route(routing)
        except Exception as exc:  # Router failure must not take down the API.
            logger.exception("Agent routing failed")
            return {
                "errors": [f"Routing failed: {exc}"],
                "status": AgentStatus.FAILED.value,
            }

        return {
            "plan": plan.model_dump(mode="json"),
            "intent": plan.intent.value,
            "status": AgentStatus.RUNNING.value,
        }

    async def execute(state: AgentState) -> dict[str, Any]:
        plan = _plan(state)
        action = _TOOL_FOR_INTENT.get(plan.intent)
        if action is None:
            return {
                "errors": ["The supervisor could not select a tool."],
                "status": AgentStatus.FAILED.value,
            }

        args = _tool_args(plan, state.get("message", ""))
        try:
            payload = await tools.invoke(action, args)
        except NoCorrectionChanges as exc:
            result = AgentToolResult(
                tool=action,
                status=AgentResultStatus.SKIPPED,
                summary=str(exc),
            )
            return {
                "results": [*state.get("results", []), result.model_dump(mode="json")],
                "final_message": str(exc),
                "status": AgentStatus.COMPLETED.value,
            }
        except (CorrectionDraftError, AgentToolError, WorkspaceError) as exc:
            result = AgentToolResult(
                tool=action,
                status=AgentResultStatus.ERROR,
                summary=str(exc),
            )
            return {
                "results": [*state.get("results", []), result.model_dump(mode="json")],
                "errors": [*state.get("errors", []), str(exc)],
                "final_message": str(exc),
                "status": AgentStatus.FAILED.value,
            }
        except Exception:
            logger.exception("Agent tool %s failed", action.value)
            message = f"The {action.value.replace('_', ' ')} step failed unexpectedly."
            result = AgentToolResult(
                tool=action,
                status=AgentResultStatus.ERROR,
                summary=message,
            )
            return {
                "results": [*state.get("results", []), result.model_dump(mode="json")],
                "errors": [*state.get("errors", []), message],
                "final_message": message,
                "status": AgentStatus.FAILED.value,
            }

        result = AgentToolResult(
            tool=action,
            status=AgentResultStatus.OK,
            summary=str(payload.get("summary", "")),
            data=_payload_data(payload),
        )
        artifacts = _artifacts(state, action, result.data)
        update: dict[str, Any] = {
            "results": [*state.get("results", []), result.model_dump(mode="json")],
            "artifacts": artifacts,
            "final_message": result.summary,
        }

        if action is AgentAction.DRAFT_CORRECTIONS:
            corrections = result.data.get("corrections") or {}
            update.update(
                {
                    "approval_id": f"appr_{uuid4().hex}",
                    "pending_action": AgentAction.APPLY_CORRECTIONS.value,
                    "pending_corrections": corrections,
                    "pending_diff": result.data.get("diff") or {},
                    "pending_proposal": {
                        "corrections": corrections,
                        "explanation": result.data.get("explanation"),
                    },
                }
            )

        return update

    async def approval(state: AgentState) -> dict[str, Any]:
        decision = interrupt(
            {
                "approval_id": state.get("approval_id"),
                "action": AgentAction.APPLY_CORRECTIONS.value,
                "question": ("Apply these resume corrections? Nothing is saved until you approve."),
                "proposal": state.get("pending_proposal") or {},
                "diff": state.get("pending_diff") or {},
            }
        )

        if isinstance(decision, dict):
            approved = bool(decision.get("approved"))
            note = decision.get("note")
        else:
            approved = bool(decision)
            note = None

        return {
            "approval": {
                "approved": approved,
                "note": str(note) if note else None,
            }
        }

    async def apply(state: AgentState) -> dict[str, Any]:
        action = AgentAction.APPLY_CORRECTIONS
        corrections = state.get("pending_corrections") or {}
        try:
            payload = await tools.invoke(
                action,
                {
                    "resume_id": _plan(state).resume_id,
                    "corrections": corrections,
                },
            )
        except (AgentToolError, WorkspaceError) as exc:
            result = AgentToolResult(
                tool=action,
                status=AgentResultStatus.ERROR,
                summary=str(exc),
            )
            return {
                "results": [*state.get("results", []), result.model_dump(mode="json")],
                "errors": [*state.get("errors", []), str(exc)],
                "final_message": str(exc),
                "status": AgentStatus.FAILED.value,
                "pending_corrections": None,
            }
        except Exception:
            logger.exception("Applying corrections failed")
            message = "Applying the approved corrections failed unexpectedly."
            result = AgentToolResult(
                tool=action,
                status=AgentResultStatus.ERROR,
                summary=message,
            )
            return {
                "results": [*state.get("results", []), result.model_dump(mode="json")],
                "errors": [*state.get("errors", []), message],
                "final_message": message,
                "status": AgentStatus.FAILED.value,
                "pending_corrections": None,
            }

        result = AgentToolResult(
            tool=action,
            status=AgentResultStatus.OK,
            summary=str(payload.get("summary", "")),
            data=_payload_data(payload),
        )
        artifacts = _artifacts(state, action, result.data)
        return {
            "results": [*state.get("results", []), result.model_dump(mode="json")],
            "artifacts": artifacts,
            "final_message": result.summary,
            "pending_corrections": None,
            "pending_proposal": None,
        }

    async def compose(state: AgentState) -> dict[str, Any]:
        plan = _plan_or_none(state)
        errors = state.get("errors") or []
        results = state.get("results") or []
        approval = state.get("approval")

        if errors:
            status = AgentStatus.FAILED
            message = f"I couldn't complete that request. {errors[0]}"
        elif plan is not None and plan.intent is AgentIntent.CLARIFY:
            status = AgentStatus.COMPLETED
            message = plan.clarification or "What would you like me to do?"
        elif plan is not None and plan.intent is AgentIntent.CORRECT_RESUME:
            status = AgentStatus.COMPLETED
            if approval is not None and not approval.get("approved"):
                message = (
                    "No changes were applied. You can refine the request or edit "
                    "the resume manually in Review."
                )
            else:
                message = _correction_message(results)
        else:
            status = AgentStatus.COMPLETED
            message = " ".join(
                result.get("summary", "") for result in results if result.get("summary")
            )
            if not message:
                message = "The request finished without a summary."

        return {
            "messages": [AIMessage(content=message)],
            "final_message": message,
            "status": status.value,
            "pending_action": None,
            "pending_diff": None,
            "pending_proposal": None,
        }

    builder = StateGraph(AgentState)
    builder.add_node("intake", intake)
    builder.add_node("route", route)
    builder.add_node("execute", execute)
    builder.add_node("approval", approval)
    builder.add_node("apply", apply)
    builder.add_node("compose", compose)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "route")
    builder.add_conditional_edges(
        "route",
        _next_after_route,
        {"execute": "execute", "compose": "compose"},
    )
    builder.add_conditional_edges(
        "execute",
        _next_after_execute,
        {"approval": "approval", "compose": "compose"},
    )
    builder.add_conditional_edges(
        "approval",
        _next_after_approval,
        {"apply": "apply", "compose": "compose"},
    )
    builder.add_edge("apply", "compose")
    builder.add_edge("compose", END)

    return builder.compile(checkpointer=checkpointer)


def _next_after_route(state: AgentState) -> str:
    if state.get("status") == AgentStatus.FAILED.value:
        return "compose"
    plan = _plan_or_none(state)
    if plan is None or plan.intent is AgentIntent.CLARIFY:
        return "compose"
    return "execute"


def _next_after_execute(state: AgentState) -> str:
    if state.get("errors"):
        return "compose"
    if state.get("pending_action") == AgentAction.APPLY_CORRECTIONS.value:
        return "approval"
    return "compose"


def _next_after_approval(state: AgentState) -> str:
    approval = state.get("approval") or {}
    return "apply" if approval.get("approved") else "compose"


def _payload_data(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def _plan(state: AgentState) -> AgentPlan:
    return AgentPlan.model_validate(state.get("plan") or {"intent": AgentIntent.CLARIFY})


def _plan_or_none(state: AgentState) -> AgentPlan | None:
    plan = state.get("plan") or {}
    if not plan:
        return None
    return AgentPlan.model_validate(plan)


def _tool_args(plan: AgentPlan, message: str) -> dict[str, Any]:
    if plan.intent is AgentIntent.REVIEW_RESUME:
        return {"resume_id": plan.resume_id}
    if plan.intent is AgentIntent.ATS_SCORE:
        return {
            "resume_id": plan.resume_id,
            "role_family": plan.role_family,
            "seniority": plan.seniority,
            "jd_id": plan.jd_id,
        }
    if plan.intent is AgentIntent.MATCH_JOB:
        return {"resume_id": plan.resume_id, "jd_id": plan.jd_id}
    if plan.intent is AgentIntent.ROLE_INSIGHTS:
        return {
            "role_family": plan.role_family,
            "seniority": plan.seniority,
            "top_n": 8,
        }
    if plan.intent is AgentIntent.CORRECT_RESUME:
        return {"resume_id": plan.resume_id, "instruction": message}
    return {}


def _artifacts(state: AgentState, action: AgentAction, data: dict[str, Any]) -> dict[str, Any]:
    artifacts = dict(state.get("artifacts") or {})
    if action is AgentAction.ATS_SCORE and data.get("report_id"):
        artifacts["ats_report_id"] = data["report_id"]
    elif action is AgentAction.MATCH_JOB and data.get("report_id"):
        artifacts["match_report_id"] = data["report_id"]
    elif action is AgentAction.APPLY_CORRECTIONS and data.get("parse_version"):
        artifacts["resume_parse_version"] = data["parse_version"]
    return artifacts


def _correction_message(results: list[dict[str, Any]]) -> str:
    applied = [result for result in results if result.get("tool") == "apply_corrections"]
    if applied:
        return (
            f"{applied[-1].get('summary', 'Corrections applied.')} "
            "Review the updated parse before using it for applications."
        )
    drafted = [result for result in results if result.get("tool") == "draft_corrections"]
    if drafted and drafted[-1].get("status") == AgentResultStatus.SKIPPED.value:
        return str(drafted[-1].get("summary", "No changes were detected."))
    return "The correction request finished."


def _role_family(value: str | None) -> RoleFamily | None:
    return RoleFamily(value) if value else None


def _seniority(value: str | None) -> Seniority | None:
    return Seniority(value) if value else None
