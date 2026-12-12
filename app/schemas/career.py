"""Contracts for generated career artifacts.

Pattern used throughout: a ``*Draft`` model is what Gemini returns (structured
output); the persisted model is built by deterministic code that validates the
draft. Gemini never sets IDs, scores, ordering, durations, or skill membership.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority

# --- roadmap -----------------------------------------------------------------------


class MiniProject(SchemaModel):
    title: NonEmptyStr
    description: NonEmptyStr
    deliverables: list[str] = Field(default_factory=list)


class RoadmapItemDraft(SchemaModel):
    skill_id: NonEmptyStr
    objectives: list[str] = Field(default_factory=list, max_length=5)
    topics: list[str] = Field(default_factory=list, max_length=10)
    practice_tasks: list[str] = Field(default_factory=list, max_length=6)
    mini_project: MiniProject | None = None
    completion_criteria: list[str] = Field(default_factory=list, max_length=5)


class RoadmapDraft(SchemaModel):
    summary: str = ""
    items: list[RoadmapItemDraft] = Field(default_factory=list)


class LearningResource(SchemaModel):
    title: NonEmptyStr
    url: NonEmptyStr = Field(pattern=r"^https://")
    kind: Literal["docs", "tutorial", "guide", "book", "course", "reference"] = "docs"


class RoadmapItem(RoadmapItemDraft):
    name: NonEmptyStr
    order: int = Field(ge=1)
    start_week: int = Field(ge=1)
    end_week: int = Field(ge=1)
    hours: float = Field(gt=0)
    reason: NonEmptyStr
    builds_on: list[str] = Field(default_factory=list)
    # Curated links (never model-written); empty when none are curated for the skill.
    resources: list[LearningResource] = Field(default_factory=list)


class Milestone(SchemaModel):
    week: int = Field(ge=1)
    title: NonEmptyStr
    skill_ids: list[str] = Field(default_factory=list)


class RoadmapStatus(StrEnum):
    DRAFT = "draft"
    ACCEPTED = "accepted"
    SUPERSEDED = "superseded"


class Roadmap(SchemaModel):
    roadmap_id: str | None = None
    resume_id: NonEmptyStr
    skill_gap_id: str | None = None
    role_family: RoleFamily
    seniority: Seniority | None = None
    weeks: int = Field(ge=1, le=52)
    hours_per_week: float = Field(gt=0, le=60)
    summary: str = ""
    items: list[RoadmapItem] = Field(default_factory=list)
    milestones: list[Milestone] = Field(default_factory=list)
    deferred_skill_ids: list[str] = Field(default_factory=list)
    soft_skill_ids: list[str] = Field(default_factory=list)
    status: RoadmapStatus = RoadmapStatus.DRAFT
    version: int = Field(default=1, ge=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Set when accepted; when two acceptances race, the later one is the one kept.
    accepted_at: datetime | None = None


# --- interview ---------------------------------------------------------------------


class QuestionCategory(StrEnum):
    DSA = "dsa"
    OOP = "oop"
    DBMS = "dbms"
    OPERATING_SYSTEMS = "operating_systems"
    COMPUTER_NETWORKS = "computer_networks"
    LANGUAGE = "language"
    FRAMEWORK = "framework"
    SYSTEM_DESIGN = "system_design"
    PROJECT = "project"
    BEHAVIORAL = "behavioral"
    ROLE_SPECIFIC = "role_specific"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class InterviewQuestionDraft(SchemaModel):
    question: NonEmptyStr
    category: QuestionCategory
    difficulty: Difficulty
    skill_ids: list[str] = Field(default_factory=list)
    project_name: str | None = None
    why_relevant: NonEmptyStr
    expected_concepts: list[str] = Field(default_factory=list, max_length=8)
    answer_guidance: str | None = None


class InterviewQuestionSetDraft(SchemaModel):
    questions: list[InterviewQuestionDraft] = Field(default_factory=list)


class InterviewQuestion(InterviewQuestionDraft):
    question_id: NonEmptyStr


class RubricScore(SchemaModel):
    correctness: int = Field(ge=0, le=5)
    completeness: int = Field(ge=0, le=5)
    clarity: int = Field(ge=0, le=5)
    problem_solving: int = Field(ge=0, le=5)


class AnswerEvaluationDraft(SchemaModel):
    rubric: RubricScore
    strengths: list[str] = Field(default_factory=list, max_length=5)
    missing_concepts: list[str] = Field(default_factory=list, max_length=8)
    improvements: list[str] = Field(default_factory=list, max_length=5)
    follow_up_question: str | None = None


class AnswerEvaluation(AnswerEvaluationDraft):
    question_id: NonEmptyStr
    answer: str
    # Deterministic: weighted rubric mean scaled to 0-100.
    score: float = Field(ge=0.0, le=100.0)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class InterviewSession(SchemaModel):
    session_id: str | None = None
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None
    focus_skill_ids: list[str] = Field(default_factory=list)
    questions: list[InterviewQuestion] = Field(default_factory=list)
    evaluations: list[AnswerEvaluation] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Set when the interview prepares for one specific posting.
    jd_id: str | None = None
    target_label: str | None = None

    @property
    def average_score(self) -> float | None:
        if not self.evaluations:
            return None
        return round(sum(item.score for item in self.evaluations) / len(self.evaluations), 2)

    def next_question(self) -> InterviewQuestion | None:
        answered = {item.question_id for item in self.evaluations}
        return next((q for q in self.questions if q.question_id not in answered), None)


class InterviewSummary(SchemaModel):
    """One past interview, for history lists."""

    session_id: str
    resume_id: str
    role_family: RoleFamily
    seniority: Seniority | None = None
    target_label: str | None = None
    jd_id: str | None = None
    created_at: datetime
    questions: int = Field(ge=0)
    answered: int = Field(ge=0)
    average_score: float | None = None

    @classmethod
    def from_session(cls, session: InterviewSession) -> "InterviewSummary":
        return cls(
            session_id=session.session_id or "",
            resume_id=session.resume_id,
            role_family=session.role_family,
            seniority=session.seniority,
            target_label=session.target_label,
            jd_id=session.jd_id,
            created_at=session.created_at,
            questions=len(session.questions),
            answered=len(session.evaluations),
            average_score=session.average_score,
        )


# --- resume feedback and improvement --------------------------------------------------


class Priority(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Recommendation(SchemaModel):
    title: NonEmptyStr
    detail: NonEmptyStr
    priority: Priority
    skill_ids: list[str] = Field(default_factory=list)


class ResumeFeedbackDraft(SchemaModel):
    headline: NonEmptyStr
    strengths: list[str] = Field(default_factory=list, max_length=6)
    weaknesses: list[str] = Field(default_factory=list, max_length=6)
    project_relevance: list[str] = Field(default_factory=list, max_length=5)
    recommendations: list[Recommendation] = Field(default_factory=list, max_length=8)


class ResumeFeedback(ResumeFeedbackDraft):
    feedback_id: str | None = None
    resume_id: NonEmptyStr
    role_family: RoleFamily
    ats_report_id: str | None = None
    skill_gap_id: str | None = None
    # Copied from the deterministic reports, never produced by the model.
    ats_score: float | None = Field(default=None, ge=0.0, le=100.0)
    required_coverage: float | None = Field(default=None, ge=0.0, le=100.0)
    missing_keywords: list[str] = Field(default_factory=list)
    dropped_claims: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BulletSection(StrEnum):
    EXPERIENCE = "experience"
    PROJECTS = "projects"


class BulletRef(SchemaModel):
    section: BulletSection
    entry_index: int = Field(ge=0)
    bullet_index: int = Field(ge=0)


class BulletRewriteDraft(SchemaModel):
    ref_id: NonEmptyStr
    rewritten: NonEmptyStr
    rationale: NonEmptyStr


class BulletRewriteSetDraft(SchemaModel):
    rewrites: list[BulletRewriteDraft] = Field(default_factory=list)


class BulletRewrite(SchemaModel):
    ref: BulletRef
    entry_label: str
    original: NonEmptyStr
    rewritten: NonEmptyStr
    rationale: NonEmptyStr
    needs_metric: bool = False


class RejectedRewrite(SchemaModel):
    ref_id: str
    reason: NonEmptyStr


class ImprovementStatus(StrEnum):
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"


class ResumeImprovement(SchemaModel):
    improvement_id: str | None = None
    resume_id: NonEmptyStr
    base_parse_version: int = Field(ge=1)
    role_family: RoleFamily | None = None
    rewrites: list[BulletRewrite] = Field(default_factory=list)
    rejected: list[RejectedRewrite] = Field(default_factory=list)
    status: ImprovementStatus = ImprovementStatus.PROPOSED
    applied_parse_version: int | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("rewrites")
    @classmethod
    def refs_are_unique(cls, rewrites: list[BulletRewrite]) -> list[BulletRewrite]:
        keys = [(r.ref.section, r.ref.entry_index, r.ref.bullet_index) for r in rewrites]
        if len(keys) != len(set(keys)):
            raise ValueError("each bullet can be rewritten only once per proposal")
        return rewrites
