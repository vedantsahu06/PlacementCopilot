"""Shared graph state.

Keep this small. Large artifacts (PDFs, full reports) belong in MongoDB and
should only be referenced here by id or a compact summary. Every key that lives
in state is copied into every checkpoint.
"""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    client_id: str
    thread_id: str
    intent: str
    resume_id: str | None
    jd_id: str | None
    next_action: str
    approval: dict[str, Any] | None
    errors: list[str]
