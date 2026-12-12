"""Live job search and job-fit contracts."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.schemas.api import JobSummary
from app.schemas.ats import ATSReport
from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority
from app.schemas.match import MatchReport

DatePosted = Literal["today", "3days", "week", "month", "all"]


class JobSearchRequest(SchemaModel):
    text: NonEmptyStr = Field(max_length=120, description="Role or keywords, e.g. 'python backend'")
    location: str | None = Field(default=None, max_length=80)
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    remote_only: bool = False
    date_posted: DatePosted = "month"
    limit: int = Field(default=10, ge=1, le=20)


class JobSearchResult(SchemaModel):
    source: Literal["live", "corpus"]
    jobs: list[JobSummary]
    query: str
    cached: bool = False
    # Set whenever results are not live (no API key, quota, outage), so the UI and the
    # agents can say that the postings come from the saved snapshot.
    fallback_reason: str | None = None
    skipped: int = Field(default=0, ge=0, description="Postings dropped as unusable")
    # Postings per source, e.g. {"job_boards": 6, "company_pages": 3}.
    sources: dict[str, int] = Field(default_factory=dict)
    # A partial failure worth showing (one source down while another worked).
    note: str | None = None


class SemanticMatch(SchemaModel):
    requirement: NonEmptyStr
    resume_evidence: NonEmptyStr
    note: str | None = None


class MissingRequirement(SchemaModel):
    requirement: NonEmptyStr
    importance: Literal["must_have", "nice_to_have"] = "must_have"
    suggestion: str | None = None


class JobFitReviewDraft(SchemaModel):
    """What the LLM returns; validated against the resume and posting before use."""

    fit_summary: str = ""
    semantic_matches: list[SemanticMatch] = Field(default_factory=list, max_length=10)
    missing_requirements: list[MissingRequirement] = Field(default_factory=list, max_length=10)
    advice: list[str] = Field(default_factory=list, max_length=6)
    keywords_to_add_if_true: list[str] = Field(default_factory=list, max_length=12)


class CompanySkill(SchemaModel):
    skill_id: NonEmptyStr
    name: NonEmptyStr
    share: float = Field(ge=0.0, le=1.0, description="Share of analyzed roles asking for it")
    you_have: bool


class CompanyRole(SchemaModel):
    title: NonEmptyStr
    location: str = ""
    url: str | None = None


class CompanyProfile(SchemaModel):
    """What a company asks for across its other open roles (computed, no LLM)."""

    company: NonEmptyStr
    source: Literal["career_page", "job_search"]
    board_url: str | None = None
    open_roles: int = Field(ge=0, description="Openings found for the company")
    analyzed_roles: int = Field(ge=0, description="Roles in the same field used for skills")
    skills: list[CompanySkill] = Field(default_factory=list)
    similar_roles: list[CompanyRole] = Field(default_factory=list)


class JobFitReview(JobFitReviewDraft):
    dropped_items: int = Field(default=0, ge=0, description="LLM claims that failed checks")


class JobFitReport(SchemaModel):
    """Hybrid ATS: deterministic scores plus an optional, validated LLM review."""

    fit_id: str | None = None
    resume_id: NonEmptyStr
    job: JobSummary
    ats: ATSReport
    match: MatchReport
    review: JobFitReview | None = None
    review_unavailable_reason: str | None = None
    company: CompanyProfile | None = None
    company_unavailable_reason: str | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UploadedJD(SchemaModel):
    """A job description the user uploaded, ready for ``/jobs/fit``."""

    jd_id: NonEmptyStr
    job: JobSummary
    read_as: Literal["text", "pdf", "docx", "image"]
    characters: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class JobFitRequest(SchemaModel):
    resume_id: NonEmptyStr
    jd_id: NonEmptyStr
    include_review: bool = True
