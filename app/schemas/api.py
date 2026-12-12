"""API-facing request and response contracts for the Phase 1E workspace."""

from datetime import UTC, datetime

from pydantic import Field, HttpUrl, field_validator

from app.schemas.common import FileType, NonEmptyStr, RoleFamily, SchemaModel, Seniority, WorkMode
from app.schemas.jd import JobSource
from app.schemas.resume import (
    CertificationEntry,
    ContactInfo,
    EducationEntry,
    ExperienceEntry,
    ProjectEntry,
    ResumeBullet,
    ResumeParse,
)

_SHA256_PATTERN = r"^[a-f0-9]{64}$"


class ResumeRecord(SchemaModel):
    """Stored upload metadata plus the extracted text (never the raw file bytes)."""

    resume_id: NonEmptyStr
    # The authenticated user who uploaded it; None for anonymous demo uploads.
    owner_id: str | None = None
    filename: NonEmptyStr
    file_type: FileType
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    text_hash: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    page_count: int | None = Field(default=None, ge=1)
    text: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResumeBundle(SchemaModel):
    """One resume and its current structured parse version."""

    resume: ResumeRecord
    parse: ResumeParse
    parse_version: int = Field(ge=1)


class ResumeListItem(SchemaModel):
    """A resume in the owner's history: metadata only, no text or parse body."""

    resume_id: str
    filename: str
    file_type: FileType
    parse_version: int
    candidate_name: str | None = None
    skill_count: int = 0
    needs_review: bool = False
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_bundle(cls, bundle: ResumeBundle) -> "ResumeListItem":
        return cls(
            resume_id=bundle.resume.resume_id,
            filename=bundle.resume.filename,
            file_type=bundle.resume.file_type,
            parse_version=bundle.parse_version,
            candidate_name=bundle.parse.contact.name,
            skill_count=len(bundle.parse.skills),
            needs_review=bundle.parse.needs_review,
            created_at=bundle.resume.created_at,
            updated_at=bundle.resume.updated_at,
        )


class ResumeCorrections(SchemaModel):
    """Partial manual corrections. Only supplied fields are applied."""

    contact: ContactInfo | None = None
    summary: str | None = None
    education: list[EducationEntry] | None = None
    experience: list[ExperienceEntry] | None = None
    projects: list[ProjectEntry] | None = None
    certifications: list[CertificationEntry] | None = None
    achievements: list[ResumeBullet] | None = None
    skill_ids: list[str] | None = None
    mark_reviewed: bool = True

    @field_validator("skill_ids")
    @classmethod
    def skill_ids_are_distinct(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [value.strip() for value in values if value.strip()]
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("skill_ids must not contain duplicates")
        return cleaned


class RoleSummary(SchemaModel):
    role_family: RoleFamily
    label: str
    description: str
    total: int = Field(ge=0)
    by_seniority: dict[Seniority, int] = Field(default_factory=dict)
    top_required_skills: list[str] = Field(default_factory=list)


class JobSummary(SchemaModel):
    id: NonEmptyStr
    company: NonEmptyStr
    role: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority
    location: NonEmptyStr
    work_mode: WorkMode
    source_url: HttpUrl | None = None
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_years_experience: float | None = Field(default=None, ge=0)
    education_level: str | None = None
    source: JobSource = "corpus"
    apply_url: str | None = None
    publisher: str | None = None
    posted_at: datetime | None = None
    excerpt: str | None = None


class ATSScoreRequest(SchemaModel):
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None
    jd_id: NonEmptyStr | None = None


class MatchRequest(SchemaModel):
    resume_id: NonEmptyStr
    jd_id: NonEmptyStr
