"""Deterministic role-insight aggregates derived from the curated corpus."""

from datetime import UTC, datetime

from pydantic import Field, model_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority, WorkMode
from app.schemas.taxonomy import SkillCategory


class SkillDemand(SchemaModel):
    skill_id: NonEmptyStr
    name: NonEmptyStr
    category: SkillCategory
    count: int = Field(ge=0)
    share: float = Field(ge=0.0, le=1.0)
    required_count: int = Field(default=0, ge=0)
    preferred_count: int = Field(default=0, ge=0)


class RoleInsights(SchemaModel):
    role_family: RoleFamily
    corpus_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    total: int = Field(ge=0)
    by_seniority: dict[Seniority, int] = Field(default_factory=dict)
    top_required_skills: list[SkillDemand] = Field(default_factory=list)
    top_preferred_skills: list[SkillDemand] = Field(default_factory=list)
    education_levels: dict[str, int] = Field(default_factory=dict)
    experience_requirements: dict[str, int] = Field(default_factory=dict)
    locations: dict[str, int] = Field(default_factory=dict)
    work_modes: dict[WorkMode, int] = Field(default_factory=dict)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def aggregates_add_up(self) -> "RoleInsights":
        if self.by_seniority and sum(self.by_seniority.values()) != self.total:
            raise ValueError("by_seniority counts must add up to total")
        for label, values in (
            ("education_levels", self.education_levels),
            ("experience_requirements", self.experience_requirements),
            ("locations", self.locations),
            ("work_modes", self.work_modes),
        ):
            if values and sum(values.values()) != self.total:
                raise ValueError(f"{label} counts must add up to total")
        for skill in [*self.top_required_skills, *self.top_preferred_skills]:
            if skill.count > self.total:
                raise ValueError(f"skill {skill.skill_id!r} demand exceeds total")
        return self
