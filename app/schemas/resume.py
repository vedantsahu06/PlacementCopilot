"""Schemas for uploaded resumes, extracted text, and structured parse output."""

import re
from datetime import UTC, datetime

from pydantic import Field, field_validator

from app.schemas.common import (
    MISSING_SECTION_PREFIX,
    Confidence,
    EmploymentType,
    FileType,
    NonEmptyStr,
    SchemaModel,
    WarningCode,
    WorkMode,
)
from app.schemas.taxonomy import SkillCategory

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class Link(SchemaModel):
    label: str | None = None
    url: NonEmptyStr


class ContactInfo(SchemaModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[Link] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def email_looks_valid(cls, email: str | None) -> str | None:
        if email is None:
            return None
        if "@" not in email or email.startswith("@") or email.endswith("@"):
            raise ValueError("email must contain a local part and a domain")
        return email

    @property
    def has_identity(self) -> bool:
        return bool(self.name or self.email or self.phone)


class DateRange(SchemaModel):
    """Dates stay as extracted strings because resumes use many partial formats."""

    raw: str | None = None
    start: str | None = None
    end: str | None = None
    is_current: bool = False


class ResumeBullet(SchemaModel):
    text: NonEmptyStr
    has_metric: bool = False
    has_action_verb: bool = False
    word_count: int = Field(default=0, ge=0)


class EducationEntry(SchemaModel):
    institution: NonEmptyStr
    degree: str | None = None
    field_of_study: str | None = None
    location: str | None = None
    dates: DateRange = Field(default_factory=DateRange)
    gpa: str | None = None
    confidence: Confidence = 1.0


class ExperienceEntry(SchemaModel):
    company: NonEmptyStr
    title: NonEmptyStr
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    location: str | None = None
    work_mode: WorkMode | None = None
    dates: DateRange = Field(default_factory=DateRange)
    bullets: list[ResumeBullet] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    raw_text: str | None = None
    confidence: Confidence = 1.0


class ProjectEntry(SchemaModel):
    name: NonEmptyStr
    description: str | None = None
    dates: DateRange = Field(default_factory=DateRange)
    bullets: list[ResumeBullet] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    confidence: Confidence = 1.0


class CertificationEntry(SchemaModel):
    name: NonEmptyStr
    issuer: str | None = None
    issued: str | None = None
    url: str | None = None


class SkillMention(SchemaModel):
    """One taxonomy match, with offsets when the mention came from source text."""

    raw: NonEmptyStr
    skill_id: str
    name: NonEmptyStr
    category: SkillCategory
    confidence: Confidence = 1.0
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    source_section: str | None = None

    @field_validator("end")
    @classmethod
    def end_follows_start(cls, end: int | None, info) -> int | None:
        start = info.data.get("start")
        if end is not None and start is not None and end < start:
            raise ValueError("end must be greater than or equal to start")
        return end


class ParseWarning(SchemaModel):
    code: NonEmptyStr
    message: str | None = None

    @field_validator("code")
    @classmethod
    def code_is_known(cls, code: str) -> str:
        known = {warning.value for warning in WarningCode}
        if code in known or code.startswith(MISSING_SECTION_PREFIX):
            return code
        raise ValueError(f"unknown warning code {code!r}")


class ResumeUpload(SchemaModel):
    filename: NonEmptyStr
    file_type: FileType
    size_bytes: int = Field(gt=0)
    sha256: str

    @field_validator("sha256")
    @classmethod
    def sha256_is_hex(cls, value: str) -> str:
        value = value.lower()
        if not _SHA256_RE.match(value):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        return value


class ExtractedResume(SchemaModel):
    upload: ResumeUpload
    text: str = ""
    page_count: int | None = Field(default=None, ge=1)
    warnings: list[ParseWarning] = Field(default_factory=list)


class ResumeParse(SchemaModel):
    """Versioned, structured result of the deterministic parser."""

    resume_id: str | None = None
    filename: NonEmptyStr
    file_type: FileType
    text_hash: str | None = None
    page_count: int | None = Field(default=None, ge=1)
    contact: ContactInfo = Field(default_factory=ContactInfo)
    summary: str | None = None
    education: list[EducationEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    certifications: list[CertificationEntry] = Field(default_factory=list)
    achievements: list[ResumeBullet] = Field(default_factory=list)
    skills: list[SkillMention] = Field(default_factory=list)
    warnings: list[ParseWarning] = Field(default_factory=list)
    confidence: Confidence = 0.0
    needs_review: bool = True
    parser_version: str = "1.0.0"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("text_hash")
    @classmethod
    def text_hash_is_hex(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.lower()
        if not _SHA256_RE.match(value):
            raise ValueError("text_hash must be 64 lowercase hexadecimal characters")
        return value
