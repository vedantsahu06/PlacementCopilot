"""Copilot chat contracts."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import NonEmptyStr, SchemaModel


class CopilotStatus(StrEnum):
    COMPLETED = "completed"
    AWAITING_APPROVAL = "awaiting_approval"
    FAILED = "failed"


class CopilotChatRequest(SchemaModel):
    message: NonEmptyStr = Field(max_length=4000)
    thread_id: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    resume_id: str | None = None


class ApprovalChange(SchemaModel):
    """One concrete change, shown before the user decides."""

    label: str
    before: str | None = None
    after: str | None = None


class ApprovalPreview(SchemaModel):
    """Exactly what approving would change, read from storage (not from the model)."""

    title: str
    changes: list[ApprovalChange] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class PendingApproval(SchemaModel):
    interrupt_id: NonEmptyStr
    tool: NonEmptyStr
    args: dict[str, Any] = Field(default_factory=dict)
    description: str = ""
    preview: ApprovalPreview | None = None


class ApprovalDecision(SchemaModel):
    interrupt_id: NonEmptyStr
    decision: Literal["approve", "reject"]
    message: str | None = Field(default=None, max_length=500)


class CopilotResumeRequest(SchemaModel):
    decisions: list[ApprovalDecision] = Field(min_length=1)


class TraceStep(SchemaModel):
    tool: NonEmptyStr
    specialist_steps: list[str] = Field(default_factory=list)


class CopilotTurn(SchemaModel):
    thread_id: NonEmptyStr
    status: CopilotStatus
    message: str = ""
    trace: list[TraceStep] = Field(default_factory=list)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    pending_approvals: list[PendingApproval] = Field(default_factory=list)
    # Facts the user must see even if the model omits them (e.g. non-live job results).
    notices: list[str] = Field(default_factory=list)
    mode: str = "multi"


class ChatMessage(SchemaModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime | None = None


class CopilotHistory(SchemaModel):
    thread_id: NonEmptyStr
    resume_id: str | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    pending_approvals: list[PendingApproval] = Field(default_factory=list)
