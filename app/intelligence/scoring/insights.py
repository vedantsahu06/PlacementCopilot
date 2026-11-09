"""Deterministic role-insight aggregates derived from the curated corpus."""

from collections import Counter
from collections.abc import Sequence

from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.common import RoleFamily, Seniority, WorkMode
from app.schemas.insights import RoleInsights, SkillDemand
from app.schemas.jd import JobDescription

DEFAULT_TOP_SKILLS = 10
NOT_SPECIFIED = "not_specified"


def build_role_insights(
    role_family: RoleFamily,
    corpus: Sequence[JobDescription],
    *,
    top_n: int = DEFAULT_TOP_SKILLS,
    taxonomy: Taxonomy | None = None,
) -> RoleInsights:
    """Aggregate one role family without an LLM or database dependency."""

    if top_n < 1:
        raise ValueError("top_n must be at least 1")

    entries = [entry for entry in corpus if entry.role_family == role_family]
    if not entries:
        raise ValueError(f"no corpus entries for role family {role_family.value}")

    versions = {entry.corpus_version for entry in entries}
    if len(versions) != 1:
        raise ValueError(f"mixed corpus versions for {role_family.value}: {sorted(versions)}")

    taxonomy = taxonomy or get_taxonomy()
    total = len(entries)

    required_counts: Counter[str] = Counter()
    preferred_counts: Counter[str] = Counter()
    by_seniority: Counter[Seniority] = Counter()
    education_levels: Counter[str] = Counter()
    experience_requirements: Counter[str] = Counter()
    locations: Counter[str] = Counter()
    work_modes: Counter[WorkMode] = Counter()

    for entry in entries:
        required_counts.update(set(entry.requirements.required_skills))
        preferred_counts.update(set(entry.requirements.preferred_skills))
        by_seniority[entry.seniority] += 1
        education_levels[entry.requirements.education_level or NOT_SPECIFIED] += 1
        experience_requirements[_experience_bucket(entry.requirements.min_years_experience)] += 1
        locations[entry.location] += 1
        work_modes[entry.work_mode] += 1

    skill_ids = sorted(set(required_counts) | set(preferred_counts))

    def demand(skill_id: str) -> SkillDemand:
        definition = taxonomy.get(skill_id)
        count = required_counts[skill_id] + preferred_counts[skill_id]
        return SkillDemand(
            skill_id=skill_id,
            name=definition.name,
            category=definition.category,
            count=count,
            share=round(count / total, 4),
            required_count=required_counts[skill_id],
            preferred_count=preferred_counts[skill_id],
        )

    def ranked(required_first: bool) -> list[SkillDemand]:
        if required_first:
            ordered = sorted(
                (skill_id for skill_id in skill_ids if required_counts[skill_id] > 0),
                key=lambda skill_id: (
                    -required_counts[skill_id],
                    -(required_counts[skill_id] + preferred_counts[skill_id]),
                    skill_id,
                ),
            )
        else:
            ordered = sorted(
                (skill_id for skill_id in skill_ids if preferred_counts[skill_id] > 0),
                key=lambda skill_id: (
                    -preferred_counts[skill_id],
                    -(required_counts[skill_id] + preferred_counts[skill_id]),
                    skill_id,
                ),
            )
        return [demand(skill_id) for skill_id in ordered[:top_n]]

    return RoleInsights(
        role_family=role_family,
        corpus_version=next(iter(versions)),
        total=total,
        by_seniority=dict(by_seniority),
        top_required_skills=ranked(required_first=True),
        top_preferred_skills=ranked(required_first=False),
        education_levels=dict(education_levels),
        experience_requirements=dict(experience_requirements),
        locations=dict(locations),
        work_modes=dict(work_modes),
    )


def _experience_bucket(years: float | None) -> str:
    if years is None:
        return NOT_SPECIFIED
    if years < 1:
        return "under_1_year"
    if years < 2:
        return "1_to_2_years"
    if years < 3:
        return "2_to_3_years"
    if years < 5:
        return "3_to_5_years"
    return "5_plus_years"
