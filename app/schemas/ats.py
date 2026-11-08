"""ATS scoring contracts. Weights are fixed and must total exactly 100."""

import math
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import Field, model_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Score
from app.schemas.resume import ParseWarning


class ATSComponent(StrEnum):
    PARSING = "parsing"
    SECTION_STRUCTURE = "section_structure"
    CONTACT_INFO = "contact_info"
    KEYWORD_COVERAGE = "keyword_coverage"
    KEYWORD_RELEVANCE = "keyword_relevance"
    FORMATTING_LENGTH = "formatting_length"
    BULLET_QUALITY = "bullet_quality"


class ATSWeights(SchemaModel):
    """User-supplied weights. Do not rebalance or reinterpret these values."""

    parsing: int = Field(default=20, ge=0, le=100)
    section_structure: int = Field(default=15, ge=0, le=100)
    contact_info: int = Field(default=5, ge=0, le=100)
    keyword_coverage: int = Field(default=30, ge=0, le=100)
    keyword_relevance: int = Field(default=10, ge=0, le=100)
    formatting_length: int = Field(default=10, ge=0, le=100)
    bullet_quality: int = Field(default=10, ge=0, le=100)

    @model_validator(mode="after")
    def weights_total_one_hundred(self) -> "ATSWeights":
        total = sum(self.as_dict().values())
        if total != 100:
            raise ValueError(f"ATS weights must total exactly 100, got {total}")
        return self

    def as_dict(self) -> dict[ATSComponent, int]:
        return {
            ATSComponent.PARSING: self.parsing,
            ATSComponent.SECTION_STRUCTURE: self.section_structure,
            ATSComponent.CONTACT_INFO: self.contact_info,
            ATSComponent.KEYWORD_COVERAGE: self.keyword_coverage,
            ATSComponent.KEYWORD_RELEVANCE: self.keyword_relevance,
            ATSComponent.FORMATTING_LENGTH: self.formatting_length,
            ATSComponent.BULLET_QUALITY: self.bullet_quality,
        }


class ATSComponentScore(SchemaModel):
    component: ATSComponent
    weight: int = Field(ge=0, le=100)
    score: Score
    weighted_score: Score
    evidence: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def weighted_score_matches(self) -> "ATSComponentScore":
        expected = self.score * self.weight / 100
        if not math.isclose(self.weighted_score, expected, abs_tol=0.01):
            raise ValueError(
                f"weighted_score for {self.component.value} must equal "
                f"score * weight / 100 ({expected:.2f})"
            )
        return self


class ATSReport(SchemaModel):
    report_id: str | None = None
    resume_id: NonEmptyStr
    target_role_family: RoleFamily
    target_jd_ids: list[str] = Field(default_factory=list)
    weights: ATSWeights = Field(default_factory=ATSWeights)
    components: list[ATSComponentScore]
    total_score: Score
    keyword_matches: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    warnings: list[ParseWarning] = Field(default_factory=list)
    scoring_version: str = "1.0.0"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def report_is_complete_and_consistent(self) -> "ATSReport":
        by_component = {item.component: item for item in self.components}
        if len(by_component) != len(self.components):
            raise ValueError("components must not repeat")
        expected = set(ATSComponent)
        if set(by_component) != expected:
            missing = sorted(item.value for item in expected - set(by_component))
            extra = sorted(item.value for item in set(by_component) - expected)
            raise ValueError(f"component mismatch; missing={missing}, extra={extra}")

        for component, weight in self.weights.as_dict().items():
            if by_component[component].weight != weight:
                raise ValueError(
                    f"component {component.value} weight {by_component[component].weight} "
                    f"does not match ATSWeights value {weight}"
                )

        expected_total = sum(item.weighted_score for item in self.components)
        if not math.isclose(self.total_score, expected_total, abs_tol=0.01):
            raise ValueError(
                f"total_score {self.total_score} must equal weighted component sum "
                f"{expected_total:.2f}"
            )
        return self
