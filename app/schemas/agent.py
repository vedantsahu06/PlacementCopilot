"""Contracts for the Phase 2 supervisor agent and its approval flow."""

from enum import StrEnum
from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority


class AgentIntent(StrEnum):
    REVIEW_RESUME = "review_resume"
    ATS_SCORE = "ats_score"
    MATCH_JOB = "match_job"
    ROLE_INSIGHTS = "role_insights"
    CORRECT_RESUME = "correct_resume"
    CLARIFY = "clarify"


class AgentStatus(StrEnum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentAction(StrEnum):
    REVIEW_RESUME = "review_resume"
    ATS_SCORE = "ats_score"
    MATCH_JOB = "match_job"
    ROLE_INSIGHTS = "role_insights"
    DRAFT_CORRECTIONS = "draft_corrections"
    APPLY_CORRECTIONS = "apply_corrections"


class AgentResultStatus(StrEnum):
    OK = "ok"
    SKIPPED = "skipped"
    ERROR = "error"


class AgentPlan(SchemaModel):
    """The supervisor's typed decision. It routes work but never computes scores."""

    intent: AgentIntent
    resume_id: str | None = None
    jd_id: str | None = None
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    clarification: str | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str | None = None


class AgentRunRequest(SchemaModel):
    message: NonEmptyStr
    thread_id: str | None = None
    resume_id: str | None = None
    jd_id: str | None = None
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None


class AgentResumeRequest(SchemaModel):
    approved: bool
    note: str | None = None


class AgentContactPatch(SchemaModel):
    """Only the contact fields the agent is allowed to change."""

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None


class AgentCorrectionDraft(SchemaModel):
    """Bounded correction proposal. Detailed entry edits stay in the Review screen."""

    contact: AgentContactPatch | None = None
    summary: str | None = None
    add_skill_ids: list[str] = Field(default_factory=list)
    remove_skill_ids: list[str] = Field(default_factory=list)
    explanation: str | None = None

    @field_validator("add_skill_ids", "remove_skill_ids")
    @classmethod
    def skill_ids_are_distinct(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("skill IDs must not contain duplicates")
        return cleaned

    @field_validator("remove_skill_ids")
    @classmethod
    def removals_do_not_overlap_additions(cls, values: list[str], info: Any) -> list[str]:
        additions = set(info.data.get("add_skill_ids") or [])
        overlap = additions.intersection(values)
        if overlap:
            raise ValueError(f"skills cannot be added and removed together: {sorted(overlap)}")
        return values


class AgentToolResult(SchemaModel):
    tool: AgentAction
    status: AgentResultStatus
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class AgentInterrupt(SchemaModel):
    approval_id: NonEmptyStr
    action: AgentAction
    question: str
    proposal: dict[str, Any] = Field(default_factory=dict)
    diff: dict[str, Any] = Field(default_factory=dict)


class AgentArtifacts(SchemaModel):
    ats_report_id: str | None = None
    match_report_id: str | None = None
    resume_parse_version: int | None = Field(default=None, ge=1)


class AgentRunResponse(SchemaModel):
    thread_id: NonEmptyStr
    status: AgentStatus
    intent: AgentIntent | None = None
    message: str = ""
    resume_id: str | None = None
    jd_id: str | None = None
    results: list[AgentToolResult] = Field(default_factory=list)
    interrupt: AgentInterrupt | None = None
    artifacts: AgentArtifacts = Field(default_factory=AgentArtifacts)
    errors: list[str] = Field(default_factory=list)
