"""Shared graph state.

Checkpoints hold compact references and summaries, never full reports or resume
documents. Reports live in the workspace store and are referenced by ID.
"""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    thread_id: str
    client_id: str

    # The current turn's input and resolved plan.
    message: str
    request_resume_id: str | None
    request_jd_id: str | None
    request_role_family: str | None
    request_seniority: str | None
    plan: dict[str, Any]
    intent: str | None

    # Compact tool outputs and artifacts. IDs point at persisted reports.
    results: list[dict[str, Any]]
    artifacts: dict[str, Any]
    errors: list[str]

    # Human-in-the-loop correction proposal.
    approval_id: str | None
    pending_action: str | None
    pending_corrections: dict[str, Any] | None
    pending_diff: dict[str, Any] | None
    pending_proposal: dict[str, Any] | None
    approval: dict[str, Any] | None

    final_message: str
    status: str
