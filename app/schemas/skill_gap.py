"""Deterministic multi-JD skill-gap contracts.

A skill gap is computed across a *set* of job descriptions. Each requirement keeps
its source JD IDs so the report can say "required by 6 of 8 backend postings"
instead of treating one company's wish list as a universal requirement.
"""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import Field

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority
from app.schemas.taxonomy import SkillCategory


class SkillStatus(StrEnum):
    MATCHED = "matched"
    # The candidate has a related skill (taxonomy ``related``) but not this one.
    # Adjacent skills never count toward coverage; they only make learning cheaper.
    ADJACENT = "adjacent"
    MISSING = "missing"


class RequirementScope(StrEnum):
    # Required by at least ``COMMON_THRESHOLD`` of the target JDs.
    COMMON = "common"
    # Required by fewer JDs; listed with its sources, never generalized.
    SPECIFIC = "specific"
    # Only ever listed as preferred / nice-to-have.
    PREFERRED_ONLY = "preferred_only"


class EvidenceSource(StrEnum):
    # Explicitly listed in the resume's skills section or summary.
    STATED = "stated"
    # Demonstrated in an experience or project entry.
    EXPERIENCE = "experience"
    PROJECT = "project"


class SkillEvidence(SchemaModel):
    source: EvidenceSource
    detail: str | None = None


class SkillDemand(SchemaModel):
    skill_id: NonEmptyStr
    name: NonEmptyStr
    category: SkillCategory
    required_by: list[str] = Field(default_factory=list)
    preferred_by: list[str] = Field(default_factory=list)
    required_share: float = Field(ge=0.0, le=1.0)
    preferred_share: float = Field(ge=0.0, le=1.0)
    scope: RequirementScope
    status: SkillStatus
    evidence: list[SkillEvidence] = Field(default_factory=list)
    adjacent_to: list[str] = Field(default_factory=list)
    priority: float = Field(ge=0.0, le=1.0)


class JDCoverage(SchemaModel):
    jd_id: NonEmptyStr
    company: NonEmptyStr
    role: NonEmptyStr
    seniority: Seniority
    required_total: int = Field(ge=0)
    required_matched: int = Field(ge=0)
    required_coverage: float = Field(ge=0.0, le=100.0)
    missing_required: list[str] = Field(default_factory=list)


class SkillGapReport(SchemaModel):
    report_id: str | None = None
    resume_id: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority | None = None
    target_jd_ids: list[str] = Field(min_length=1)
    skills: list[SkillDemand] = Field(default_factory=list)
    per_jd: list[JDCoverage] = Field(default_factory=list)
    common_required_coverage: float = Field(ge=0.0, le=100.0)
    required_coverage: float = Field(ge=0.0, le=100.0)
    preferred_coverage: float = Field(ge=0.0, le=100.0)
    matched: list[str] = Field(default_factory=list)
    adjacent: list[str] = Field(default_factory=list)
    missing_common: list[str] = Field(default_factory=list)
    missing_specific: list[str] = Field(default_factory=list)
    missing_preferred: list[str] = Field(default_factory=list)
    common_threshold: float = Field(ge=0.0, le=1.0)
    engine_version: str = "1.0.0"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def priority_gaps(self, limit: int = 10) -> list[SkillDemand]:
        """Missing or adjacent skills ordered by deterministic priority."""

        gaps = [skill for skill in self.skills if skill.status is not SkillStatus.MATCHED]
        return sorted(gaps, key=lambda skill: (-skill.priority, skill.skill_id))[:limit]
