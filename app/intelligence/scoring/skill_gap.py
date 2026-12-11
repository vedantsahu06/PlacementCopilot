"""Deterministic multi-JD skill-gap analysis.

Rules, kept deliberately explainable:

* Skills are compared by canonical taxonomy ID. Aliases (Node.js / NodeJS, Postgres /
  PostgreSQL, K8s / Kubernetes, JS / JavaScript) are resolved by the taxonomy at parse
  and extraction time, so this module never does string or fuzzy matching.
* A skill is ``matched`` only when the resume itself contains that skill.
* A skill is ``adjacent`` when the candidate has a taxonomy-related skill. Adjacent
  skills do not count toward coverage; they lower the cost of learning.
* ``common`` requirements are required by at least ``COMMON_THRESHOLD`` of the target
  JDs. Everything else keeps its source JD IDs and is never generalized.
* Priority = 0.75 * required_share + 0.25 * preferred_share, so a skill demanded by
  more postings is learned first.
"""

import logging
from collections.abc import Sequence

from app.intelligence.scoring.common import resume_skill_ids
from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription
from app.schemas.resume import ResumeParse
from app.schemas.skill_gap import (
    EvidenceSource,
    JDCoverage,
    RequirementScope,
    SkillDemand,
    SkillEvidence,
    SkillGapReport,
    SkillStatus,
)

logger = logging.getLogger(__name__)

COMMON_THRESHOLD = 0.5
_REQUIRED_WEIGHT = 0.75
_PREFERRED_WEIGHT = 0.25
_STATED_SECTIONS = {"skills", "summary", None}


class SkillGapError(ValueError):
    """The gap cannot be computed from the supplied inputs."""


def compute_skill_gap(
    resume: ResumeParse,
    jds: Sequence[JobDescription],
    *,
    resume_id: str,
    role_family: RoleFamily,
    seniority: Seniority | None = None,
    taxonomy: Taxonomy | None = None,
    common_threshold: float = COMMON_THRESHOLD,
) -> SkillGapReport:
    if not jds:
        raise SkillGapError("At least one job description is required for a skill gap.")
    taxonomy = taxonomy or get_taxonomy()
    unique_jds = list({jd.id: jd for jd in jds}.values())
    total = len(unique_jds)

    owned = set(resume_skill_ids(resume))
    evidence = _evidence(resume)

    required_by: dict[str, list[str]] = {}
    preferred_by: dict[str, list[str]] = {}
    for jd in unique_jds:
        for skill_id in dict.fromkeys(jd.requirements.required_skills):
            required_by.setdefault(skill_id, []).append(jd.id)
        for skill_id in dict.fromkeys(jd.requirements.preferred_skills):
            if skill_id not in jd.requirements.required_skills:
                preferred_by.setdefault(skill_id, []).append(jd.id)

    demands: list[SkillDemand] = []
    for skill_id in dict.fromkeys([*required_by, *preferred_by]):
        try:
            definition = taxonomy.get(skill_id)
        except KeyError:
            # Corpus skills are validated against the taxonomy, so this indicates drift
            # between a user-supplied JD and the taxonomy. Surface it, do not guess.
            logger.warning("Skipping skill %r: not in taxonomy", skill_id)
            continue
        required = required_by.get(skill_id, [])
        preferred = preferred_by.get(skill_id, [])
        required_share = len(required) / total
        preferred_share = len(preferred) / total
        if required_share >= common_threshold:
            scope = RequirementScope.COMMON
        elif required:
            scope = RequirementScope.SPECIFIC
        else:
            scope = RequirementScope.PREFERRED_ONLY

        adjacent_to = sorted(_related(taxonomy, skill_id) & owned)
        if skill_id in owned:
            status = SkillStatus.MATCHED
        elif adjacent_to:
            status = SkillStatus.ADJACENT
        else:
            status = SkillStatus.MISSING

        demands.append(
            SkillDemand(
                skill_id=skill_id,
                name=definition.name,
                category=definition.category,
                required_by=required,
                preferred_by=preferred,
                required_share=round(required_share, 4),
                preferred_share=round(preferred_share, 4),
                scope=scope,
                status=status,
                evidence=evidence.get(skill_id, []) if status is SkillStatus.MATCHED else [],
                adjacent_to=adjacent_to if status is SkillStatus.ADJACENT else [],
                priority=round(
                    _REQUIRED_WEIGHT * required_share + _PREFERRED_WEIGHT * preferred_share, 4
                ),
            )
        )

    demands.sort(key=lambda item: (-item.priority, item.skill_id))
    by_scope = {scope: [d for d in demands if d.scope is scope] for scope in RequirementScope}
    required_demands = [d for d in demands if d.required_by]

    def missing(items: list[SkillDemand]) -> list[str]:
        return [d.skill_id for d in items if d.status is not SkillStatus.MATCHED]

    return SkillGapReport(
        resume_id=resume_id,
        role_family=role_family,
        seniority=seniority,
        target_jd_ids=[jd.id for jd in unique_jds],
        skills=demands,
        per_jd=[_jd_coverage(jd, owned) for jd in unique_jds],
        common_required_coverage=_coverage(by_scope[RequirementScope.COMMON]),
        required_coverage=_coverage(required_demands),
        preferred_coverage=_coverage(by_scope[RequirementScope.PREFERRED_ONLY]),
        matched=[d.skill_id for d in demands if d.status is SkillStatus.MATCHED],
        adjacent=[d.skill_id for d in demands if d.status is SkillStatus.ADJACENT],
        missing_common=missing(by_scope[RequirementScope.COMMON]),
        missing_specific=missing(by_scope[RequirementScope.SPECIFIC]),
        missing_preferred=missing(by_scope[RequirementScope.PREFERRED_ONLY]),
        common_threshold=common_threshold,
    )


def _coverage(items: list[SkillDemand]) -> float:
    if not items:
        return 100.0
    matched = sum(1 for item in items if item.status is SkillStatus.MATCHED)
    return round(100.0 * matched / len(items), 2)


def _jd_coverage(jd: JobDescription, owned: set[str]) -> JDCoverage:
    required = list(dict.fromkeys(jd.requirements.required_skills))
    matched = [skill_id for skill_id in required if skill_id in owned]
    return JDCoverage(
        jd_id=jd.id,
        company=jd.company,
        role=jd.role,
        seniority=jd.seniority,
        required_total=len(required),
        required_matched=len(matched),
        required_coverage=round(100.0 * len(matched) / len(required), 2) if required else 100.0,
        missing_required=[skill_id for skill_id in required if skill_id not in owned],
    )


def _related(taxonomy: Taxonomy, skill_id: str) -> set[str]:
    """Symmetric taxonomy relation: A relates to B if either lists the other."""

    related = set(taxonomy.get(skill_id).related)
    related.update(skill.id for skill in taxonomy.skills if skill_id in skill.related)
    related.discard(skill_id)
    return related


def _evidence(resume: ResumeParse) -> dict[str, list[SkillEvidence]]:
    result: dict[str, list[SkillEvidence]] = {}

    def add(skill_id: str, item: SkillEvidence) -> None:
        bucket = result.setdefault(skill_id, [])
        if item not in bucket:
            bucket.append(item)

    for mention in resume.skills:
        if mention.source_section in _STATED_SECTIONS:
            add(mention.skill_id, SkillEvidence(source=EvidenceSource.STATED))
    for entry in resume.experience:
        for skill_id in entry.skills:
            add(
                skill_id,
                SkillEvidence(
                    source=EvidenceSource.EXPERIENCE, detail=f"{entry.title} at {entry.company}"
                ),
            )
    for project in resume.projects:
        for skill_id in project.skills:
            add(skill_id, SkillEvidence(source=EvidenceSource.PROJECT, detail=project.name))
    # Mentions found elsewhere (for example inside bullets) still count as stated.
    for mention in resume.skills:
        if mention.skill_id not in result:
            add(mention.skill_id, SkillEvidence(source=EvidenceSource.STATED))
    return result
