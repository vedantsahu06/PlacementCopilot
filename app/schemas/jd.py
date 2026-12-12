"""Schemas for curated and user-submitted job descriptions."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, HttpUrl, model_validator

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority, WorkMode

JobSource = Literal["corpus", "live", "company", "uploaded"]


class JDRequirements(SchemaModel):
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_years_experience: float | None = Field(default=None, ge=0)
    education_level: str | None = None
    responsibilities: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)


class JobDescription(SchemaModel):
    """One market-corpus or user-submitted posting."""

    id: NonEmptyStr
    # None only for a posting the user uploaded or pasted (no public URL to point at).
    source_url: HttpUrl | None = None
    source_title: str | None = None
    company: NonEmptyStr
    role: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority
    location: NonEmptyStr
    work_mode: WorkMode
    collected_at: date
    corpus_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    raw_text: str = Field(min_length=40)
    requirements: JDRequirements = Field(default_factory=JDRequirements)
    notes: str | None = None
    verified: bool = False
    # "corpus": the curated snapshot shipped with the app. "live": fetched from a job
    # search API at runtime. "company": a company's official career page (Greenhouse,
    # Lever, Ashby). "uploaded": a JD the user uploaded or pasted. For all but "corpus"
    # role family and seniority are inferred, not curated.
    source: JobSource = "corpus"
    apply_url: str | None = None
    publisher: str | None = None
    posted_at: datetime | None = None

    @model_validator(mode="after")
    def skills_are_distinct_ids(self) -> "JobDescription":
        for label, values in (
            ("required_skills", self.requirements.required_skills),
            ("preferred_skills", self.requirements.preferred_skills),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} contains duplicate skill ids")
            if any(not value.strip() for value in values):
                raise ValueError(f"{label} contains an empty skill id")
        return self


class CorpusManifest(SchemaModel):
    corpus_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    generated_at: date
    total: int = Field(ge=0)
    by_family: dict[RoleFamily, int] = Field(default_factory=dict)
    by_seniority: dict[Seniority, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def counts_add_up(self) -> "CorpusManifest":
        if self.by_family and sum(self.by_family.values()) != self.total:
            raise ValueError("by_family counts must add up to total")
        if self.by_seniority and sum(self.by_seniority.values()) != self.total:
            raise ValueError("by_seniority counts must add up to total")
        return self
