"""Deterministic candidate-to-JD match contracts."""

import math
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import Field, model_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Score, Seniority


class MatchDimension(StrEnum):
    REQUIRED_SKILLS = "required_skills"
    PREFERRED_SKILLS = "preferred_skills"
    EXPERIENCE = "experience"
    EDUCATION = "education"
    PROJECT_RELEVANCE = "project_relevance"
    SENIORITY = "seniority"


class MatchWeights(SchemaModel):
    """Fixed, documented match weights. They are separate from ATS weights."""

    required_skills: int = Field(default=35, ge=0, le=100)
    preferred_skills: int = Field(default=10, ge=0, le=100)
    experience: int = Field(default=20, ge=0, le=100)
    education: int = Field(default=10, ge=0, le=100)
    project_relevance: int = Field(default=15, ge=0, le=100)
    seniority: int = Field(default=10, ge=0, le=100)

    @model_validator(mode="after")
    def weights_total_one_hundred(self) -> "MatchWeights":
        total = sum(self.as_dict().values())
        if total != 100:
            raise ValueError(f"Match weights must total exactly 100, got {total}")
        return self

    def as_dict(self) -> dict[MatchDimension, int]:
        return {
            MatchDimension.REQUIRED_SKILLS: self.required_skills,
            MatchDimension.PREFERRED_SKILLS: self.preferred_skills,
            MatchDimension.EXPERIENCE: self.experience,
            MatchDimension.EDUCATION: self.education,
            MatchDimension.PROJECT_RELEVANCE: self.project_relevance,
            MatchDimension.SENIORITY: self.seniority,
        }


class MatchComponentScore(SchemaModel):
    dimension: MatchDimension
    weight: int = Field(ge=0, le=100)
    score: Score
    weighted_score: Score
    evidence: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def weighted_score_matches(self) -> "MatchComponentScore":
        expected = self.score * self.weight / 100
        if not math.isclose(self.weighted_score, expected, abs_tol=0.01):
            raise ValueError(
                f"weighted_score for {self.dimension.value} must equal "
                f"score * weight / 100 ({expected:.2f})"
            )
        return self


class MatchReport(SchemaModel):
    report_id: str | None = None
    resume_id: NonEmptyStr
    target_jd_id: NonEmptyStr
    target_role_family: RoleFamily
    target_seniority: Seniority
    weights: MatchWeights = Field(default_factory=MatchWeights)
    components: list[MatchComponentScore]
    total_score: Score
    matched_skills: list[str] = Field(default_factory=list)
    missing_required_skills: list[str] = Field(default_factory=list)
    missing_preferred_skills: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    resume_years_experience: float = Field(default=0.0, ge=0)
    scoring_version: str = "1.0.0"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def report_is_complete_and_consistent(self) -> "MatchReport":
        by_dimension = {item.dimension: item for item in self.components}
        if len(by_dimension) != len(self.components):
            raise ValueError("components must not repeat")
        expected = set(MatchDimension)
        if set(by_dimension) != expected:
            missing = sorted(item.value for item in expected - set(by_dimension))
            extra = sorted(item.value for item in set(by_dimension) - expected)
            raise ValueError(f"dimension mismatch; missing={missing}, extra={extra}")

        for dimension, weight in self.weights.as_dict().items():
            if by_dimension[dimension].weight != weight:
                raise ValueError(
                    f"component {dimension.value} weight {by_dimension[dimension].weight} "
                    f"does not match MatchWeights value {weight}"
                )

        expected_total = sum(item.weighted_score for item in self.components)
        if not math.isclose(self.total_score, expected_total, abs_tol=0.01):
            raise ValueError(
                f"total_score {self.total_score} must equal weighted component sum "
                f"{expected_total:.2f}"
            )
        return self
