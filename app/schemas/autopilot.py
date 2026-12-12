"""Career agents run: one request runs every specialist and streams its steps."""

from typing import Any, Literal

from pydantic import Field

from app.schemas.career import InterviewSession, Roadmap
from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority
from app.schemas.jobs import JobFitReport, JobSearchResult
from app.schemas.skill_gap import SkillGapReport

AgentName = Literal[
    "resume_agent", "job_market_agent", "ats_agent", "learning_agent", "interview_agent"
]
StepStatus = Literal["running", "done", "skipped", "error"]


class AgentRunRequest(SchemaModel):
    resume_id: NonEmptyStr
    # Everything below is optional: the resume agent infers what is left out.
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    query: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=80)
    remote_only: bool = False
    fit_count: int = Field(default=3, ge=1, le=5, description="Postings that get an AI review")
    weeks: int = Field(default=8, ge=1, le=52)
    hours_per_week: float = Field(default=10, gt=0, le=60)
    interview_questions: int = Field(default=5, ge=1, le=10)


class CareerProfile(SchemaModel):
    role_family: RoleFamily
    seniority: Seniority
    experience_years: float
    location: str | None = None
    query: NonEmptyStr
    reasons: list[str] = Field(default_factory=list)


class AgentStep(SchemaModel):
    """One progress event. ``step`` is stable so the UI can update a row in place."""

    type: Literal["step"] = "step"
    step: NonEmptyStr
    agent: AgentName
    status: StepStatus
    message: str = ""
    data: dict[str, Any] | None = None


class AgentRunResult(SchemaModel):
    type: Literal["result"] = "result"
    resume_id: NonEmptyStr
    profile: CareerProfile | None = None
    search: JobSearchResult | None = None
    fits: list[JobFitReport] = Field(default_factory=list)
    skill_gap: SkillGapReport | None = None
    roadmap: Roadmap | None = None
    interview: InterviewSession | None = None
    errors: dict[str, str] = Field(default_factory=dict)
