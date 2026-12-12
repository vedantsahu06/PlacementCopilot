"""Shared enums, constants, and constrained scalar types."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
Score = Annotated[float, Field(ge=0.0, le=100.0)]
NonEmptyStr = Annotated[str, Field(min_length=1)]


class SchemaModel(BaseModel):
    """Base for request/response and stored-document schemas."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RoleFamily(StrEnum):
    BACKEND = "backend"
    FRONTEND = "frontend"
    FULLSTACK = "fullstack"
    MOBILE = "mobile"
    DATA_ENGINEERING = "data_engineering"
    DATA_SCIENCE = "data_science"
    AI_ML = "ai_ml"
    DEVOPS_CLOUD = "devops_cloud"
    CYBERSECURITY = "cybersecurity"
    QA_AUTOMATION = "qa_automation"
    EMBEDDED_IOT = "embedded_iot"
    IT_NETWORK = "it_network"


ROLE_FAMILIES: tuple[RoleFamily, ...] = tuple(RoleFamily)
assert len(ROLE_FAMILIES) == 12


class Seniority(StrEnum):
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"


class WorkMode(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class EmploymentType(StrEnum):
    INTERNSHIP = "internship"
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    FREELANCE = "freelance"
    TRAINING = "training"
    OTHER = "other"


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"


class ResumeSection(StrEnum):
    CONTACT = "contact"
    SUMMARY = "summary"
    EDUCATION = "education"
    EXPERIENCE = "experience"
    PROJECTS = "projects"
    SKILLS = "skills"
    CERTIFICATIONS = "certifications"
    ACHIEVEMENTS = "achievements"
    OTHER = "other"


class WarningCode(StrEnum):
    SCANNED_PDF = "SCANNED_PDF"
    LOW_TEXT_QUALITY = "LOW_TEXT_QUALITY"
    MULTI_COLUMN_LAYOUT = "MULTI_COLUMN_LAYOUT"
    UNPARSED_DATE_RANGE = "UNPARSED_DATE_RANGE"
    UNPARSED_ENTRY = "UNPARSED_ENTRY"
    NO_BULLETS = "NO_BULLETS"
    UNKNOWN_SKILLS = "UNKNOWN_SKILLS"
    TEXT_TRUNCATED = "TEXT_TRUNCATED"
    LLM_ASSISTED = "LLM_ASSISTED"


MISSING_SECTION_PREFIX = "MISSING_SECTION:"


def missing_section_code(section: ResumeSection | str) -> str:
    """Build the documented ``MISSING_SECTION:<name>`` warning code."""

    value = section.value if isinstance(section, ResumeSection) else section
    return f"{MISSING_SECTION_PREFIX}{value}"
