"""Request contracts for the career endpoints."""

from pydantic import Field

from app.schemas.career import QuestionCategory, RoadmapStatus
from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority


class SkillGapRequest(SchemaModel):
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None
    jd_ids: list[NonEmptyStr] | None = Field(default=None, max_length=20)
    query: str | None = Field(default=None, max_length=300)


class RoadmapRequest(SchemaModel):
    resume_id: NonEmptyStr
    skill_gap_id: str | None = None
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    weeks: int = Field(default=8, ge=1, le=52)
    hours_per_week: float = Field(default=10, gt=0, le=60)


class RoadmapStatusRequest(SchemaModel):
    status: RoadmapStatus


class FeedbackRequest(SchemaModel):
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None


class ImprovementRequest(SchemaModel):
    resume_id: NonEmptyStr
    role_family: RoleFamily | None = None
    limit: int = Field(default=6, ge=1, le=12)


class ImprovementDecision(SchemaModel):
    approved: bool
    # Apply only these rewrite indexes; None applies all of them.
    accepted_indexes: list[int] | None = None


class InterviewStartRequest(SchemaModel):
    resume_id: NonEmptyStr
    # Optional when jd_id is given: the posting's role family is used.
    role_family: RoleFamily | None = None
    # Prepare for one specific posting (curated, live, or one you uploaded).
    jd_id: str | None = None
    seniority: Seniority | None = None
    count: int = Field(default=6, ge=1, le=15)
    categories: list[QuestionCategory] | None = None
    focus_skill_ids: list[str] | None = None


class InterviewAnswerRequest(SchemaModel):
    question_id: NonEmptyStr
    answer: str = Field(max_length=6000)
