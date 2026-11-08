"""Schemas for the hand-curated skill taxonomy."""

from datetime import date
from enum import StrEnum

from pydantic import Field, model_validator

from app.schemas.common import NonEmptyStr, SchemaModel


class SkillCategory(StrEnum):
    LANGUAGE = "language"
    FRAMEWORK = "framework"
    LIBRARY = "library"
    DATABASE = "database"
    CLOUD = "cloud"
    DEVOPS = "devops"
    DATA = "data"
    AI_ML = "ai_ml"
    MOBILE = "mobile"
    TESTING = "testing"
    SECURITY = "security"
    EMBEDDED = "embedded"
    NETWORKING = "networking"
    TOOL = "tool"
    CONCEPT = "concept"
    SOFT_SKILL = "soft_skill"


class SkillDefinition(SchemaModel):
    """One canonical skill and every spelling the matcher should recognize."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_+.#/-]*$")
    name: NonEmptyStr
    category: SkillCategory
    aliases: list[NonEmptyStr] = Field(default_factory=list)
    case_sensitive: bool = False
    related: list[str] = Field(default_factory=list)
    description: str | None = None

    @model_validator(mode="after")
    def names_are_unique(self) -> "SkillDefinition":
        seen: set[str] = set()
        for alias in [self.name, *self.aliases]:
            key = alias if self.case_sensitive else alias.casefold()
            if key in seen:
                raise ValueError(f"duplicate name or alias {alias!r}")
            seen.add(key)
        return self

    @property
    def all_names(self) -> list[str]:
        """Canonical name plus aliases, used by the matcher."""

        return [self.name, *self.aliases]


class TaxonomyDocument(SchemaModel):
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    updated_at: date
    skills: list[SkillDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def identifiers_and_names_are_unique(self) -> "TaxonomyDocument":
        ids: set[str] = set()
        names: set[str] = set()
        for skill in self.skills:
            if skill.id in ids:
                raise ValueError(f"duplicate skill id {skill.id!r}")
            if skill.name.casefold() in names:
                raise ValueError(f"duplicate canonical skill name {skill.name!r}")
            ids.add(skill.id)
            names.add(skill.name.casefold())
        return self
