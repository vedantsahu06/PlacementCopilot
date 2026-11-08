"""Load the curated taxonomy and match text deterministically.

Matching rules:
- Longer aliases win over shorter ones, so "React Native" never resolves to React.
- Matches require token boundaries, so "Java" does not match inside "JavaScript".
- Case-sensitive entries exist for ambiguous names such as Go and R.
- Every match records its source offsets for review and debugging.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.schemas.resume import SkillMention
from app.schemas.taxonomy import SkillDefinition, TaxonomyDocument

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TAXONOMY_PATH = PROJECT_ROOT / "data" / "taxonomy" / "skills.json"

_LEFT_BOUNDARY = r"(?<![A-Za-z0-9_])"
_RIGHT_BOUNDARY = r"(?![A-Za-z0-9_])"


@dataclass(frozen=True, slots=True)
class SkillMatch:
    definition: SkillDefinition
    raw: str
    start: int
    end: int
    confidence: float

    @property
    def skill_id(self) -> str:
        return self.definition.id

    def to_mention(self, source_section: str | None = None) -> SkillMention:
        return SkillMention(
            raw=self.raw,
            skill_id=self.definition.id,
            name=self.definition.name,
            category=self.definition.category,
            confidence=self.confidence,
            start=self.start,
            end=self.end,
            source_section=source_section,
        )


@dataclass(frozen=True, slots=True)
class _AliasPattern:
    alias: str
    definition: SkillDefinition
    pattern: re.Pattern[str]


class Taxonomy:
    def __init__(self, document: TaxonomyDocument) -> None:
        self.document = document
        self.skills = tuple(document.skills)
        self.by_id = {skill.id: skill for skill in self.skills}
        self._validate_related_ids()
        self._patterns = self._build_patterns()

    @property
    def version(self) -> str:
        return self.document.version

    def get(self, skill_id: str) -> SkillDefinition:
        try:
            return self.by_id[skill_id]
        except KeyError as exc:
            raise KeyError(f"unknown skill id {skill_id!r}") from exc

    def match(self, text: str) -> list[SkillMatch]:
        """Return non-overlapping matches ordered by position in the text."""

        if not text:
            return []

        selected: list[SkillMatch] = []
        occupied: list[tuple[int, int]] = []
        for entry in self._patterns:
            for found in entry.pattern.finditer(text):
                start, end = found.span()
                overlaps = any(
                    start < taken_end and end > taken_start for taken_start, taken_end in occupied
                )
                if overlaps:
                    continue
                raw = found.group(0)
                confidence = 1.0 if raw.casefold() == entry.definition.name.casefold() else 0.95
                selected.append(
                    SkillMatch(
                        definition=entry.definition,
                        raw=raw,
                        start=start,
                        end=end,
                        confidence=confidence,
                    )
                )
                occupied.append((start, end))

        selected.sort(key=lambda item: (item.start, item.end, item.skill_id))
        return selected

    def skill_ids(self, text: str) -> list[str]:
        """Unique canonical ids in first-appearance order."""

        seen: set[str] = set()
        result: list[str] = []
        for match in self.match(text):
            if match.skill_id not in seen:
                seen.add(match.skill_id)
                result.append(match.skill_id)
        return result

    def mentions(self, text: str, source_section: str | None = None) -> list[SkillMention]:
        return [match.to_mention(source_section) for match in self.match(text)]

    def _build_patterns(self) -> tuple[_AliasPattern, ...]:
        entries: list[_AliasPattern] = []
        alias_owners: dict[str, str] = {}
        for skill in self.skills:
            for alias in skill.all_names:
                key = f"cs:{alias}" if skill.case_sensitive else alias.casefold()
                owner = alias_owners.get(key)
                if owner is not None and owner != skill.id:
                    raise ValueError(f"alias {alias!r} is shared by {owner!r} and {skill.id!r}")
                alias_owners[key] = skill.id
                flags = 0 if skill.case_sensitive else re.IGNORECASE
                pattern = re.compile(
                    f"{_LEFT_BOUNDARY}{re.escape(alias)}{_RIGHT_BOUNDARY}",
                    flags,
                )
                entries.append(_AliasPattern(alias=alias, definition=skill, pattern=pattern))

        entries.sort(key=lambda entry: (-len(entry.alias), entry.definition.id, entry.alias))
        return tuple(entries)

    def _validate_related_ids(self) -> None:
        for skill in self.skills:
            unknown = [related for related in skill.related if related not in self.by_id]
            if unknown:
                raise ValueError(f"skill {skill.id!r} references unknown related ids {unknown}")


@lru_cache(maxsize=4)
def load_taxonomy(path: Path | str = DEFAULT_TAXONOMY_PATH) -> Taxonomy:
    taxonomy_path = Path(path)
    document = TaxonomyDocument.model_validate_json(taxonomy_path.read_text(encoding="utf-8"))
    return Taxonomy(document)


def get_taxonomy() -> Taxonomy:
    return load_taxonomy()
