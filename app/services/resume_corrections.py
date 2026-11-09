"""Apply deterministic manual corrections to a parsed resume."""

from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.api import ResumeCorrections
from app.schemas.resume import ContactInfo, ResumeParse, SkillMention

_LIST_FIELDS = (
    "education",
    "experience",
    "projects",
    "certifications",
    "achievements",
)


class ResumeCorrectionError(ValueError):
    """A correction references data the taxonomy cannot resolve."""


def apply_corrections(
    parse: ResumeParse,
    corrections: ResumeCorrections,
    *,
    taxonomy: Taxonomy | None = None,
) -> ResumeParse:
    """Merge supplied corrections and return a new validated parse.

    Lists replace the previous value; omitted fields stay untouched. Contact fields
    merge individually so a small edit does not erase links or other details.
    """

    taxonomy = taxonomy or get_taxonomy()
    supplied = corrections.model_fields_set
    data = parse.model_dump()

    if "contact" in supplied:
        if corrections.contact is None:
            data["contact"] = ContactInfo().model_dump()
        else:
            merged = parse.contact.model_dump()
            merged.update(corrections.contact.model_dump(exclude_unset=True))
            data["contact"] = ContactInfo.model_validate(merged).model_dump()

    if "summary" in supplied:
        data["summary"] = (corrections.summary or "").strip() or None

    for field in _LIST_FIELDS:
        if field in supplied:
            values = getattr(corrections, field)
            data[field] = [value.model_dump() for value in values] if values else []

    if "skill_ids" in supplied:
        skill_ids = list(dict.fromkeys(corrections.skill_ids or []))
        data["skills"] = [_manual_skill(skill_id, taxonomy).model_dump() for skill_id in skill_ids]

    if corrections.mark_reviewed:
        data["needs_review"] = False

    return ResumeParse.model_validate(data)


def _manual_skill(skill_id: str, taxonomy: Taxonomy) -> SkillMention:
    try:
        definition = taxonomy.get(skill_id)
    except KeyError as exc:
        raise ResumeCorrectionError(f"unknown skill id {skill_id!r}") from exc
    return SkillMention(
        raw=definition.name,
        skill_id=definition.id,
        name=definition.name,
        category=definition.category,
        confidence=1.0,
        start=None,
        end=None,
        source_section="skills",
    )
