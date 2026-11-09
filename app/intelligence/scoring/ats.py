"""Deterministic, role-specific ATS scoring."""

from collections import Counter
from collections.abc import Sequence

from app.intelligence.scoring.common import (
    clamp_score,
    jd_skill_sets,
    resume_skill_ids,
)
from app.schemas.ats import ATSComponent, ATSComponentScore, ATSReport, ATSWeights
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription
from app.schemas.resume import ResumeParse

_SECTION_POINTS: tuple[tuple[str, int], ...] = (
    ("experience", 30),
    ("education", 25),
    ("skills", 25),
    ("projects", 10),
    ("summary", 5),
    ("certifications", 3),
    ("achievements", 2),
)
_CONTACT_POINTS: tuple[tuple[str, int], ...] = (
    ("name", 25),
    ("email", 30),
    ("phone", 20),
    ("location", 15),
    ("links", 10),
)


def score_ats(
    resume: ResumeParse,
    target_jds: Sequence[JobDescription],
    *,
    weights: ATSWeights | None = None,
    target_role_family: RoleFamily | None = None,
    resume_id: str | None = None,
) -> ATSReport:
    """Score one parsed resume against one or more target job descriptions."""

    weights = weights or ATSWeights()
    target_role_family = _resolve_role_family(target_jds, target_role_family)

    resume_skills = set(resume_skill_ids(resume))
    required, preferred = jd_skill_sets(target_jds)
    matched_required = [skill_id for skill_id in required if skill_id in resume_skills]
    missing_required = [skill_id for skill_id in required if skill_id not in resume_skills]
    matched_preferred = [skill_id for skill_id in preferred if skill_id in resume_skills]
    missing_preferred = [skill_id for skill_id in preferred if skill_id not in resume_skills]

    components = [
        _component(
            ATSComponent.PARSING,
            weights.parsing,
            *_parsing_score(resume),
        ),
        _component(
            ATSComponent.SECTION_STRUCTURE,
            weights.section_structure,
            *_section_score(resume),
        ),
        _component(
            ATSComponent.CONTACT_INFO,
            weights.contact_info,
            *_contact_score(resume),
        ),
        _component(
            ATSComponent.KEYWORD_COVERAGE,
            weights.keyword_coverage,
            *_coverage_score(
                required,
                preferred,
                matched_required,
                matched_preferred,
            ),
        ),
        _component(
            ATSComponent.KEYWORD_RELEVANCE,
            weights.keyword_relevance,
            *_relevance_score(resume, matched_required, matched_preferred),
        ),
        _component(
            ATSComponent.FORMATTING_LENGTH,
            weights.formatting_length,
            *_formatting_score(resume),
        ),
        _component(
            ATSComponent.BULLET_QUALITY,
            weights.bullet_quality,
            *_bullet_score(resume),
        ),
    ]

    return ATSReport(
        resume_id=resume_id or resume.resume_id or resume.filename,
        target_role_family=target_role_family,
        target_jd_ids=[jd.id for jd in target_jds],
        weights=weights,
        components=components,
        total_score=round(sum(component.weighted_score for component in components), 2),
        keyword_matches=[*matched_required, *matched_preferred],
        missing_keywords=[*missing_required, *missing_preferred],
        warnings=list(resume.warnings),
    )


def score_ats_for_role(
    resume: ResumeParse,
    role_family: RoleFamily,
    corpus: Sequence[JobDescription],
    *,
    seniority: Seniority | None = None,
    weights: ATSWeights | None = None,
    resume_id: str | None = None,
) -> ATSReport:
    """Convenience wrapper that uses all matching corpus JDs as the target set."""

    targets = [
        jd
        for jd in corpus
        if jd.role_family == role_family and (seniority is None or jd.seniority == seniority)
    ]
    if not targets:
        raise ValueError(f"no corpus entries for {role_family.value}/{seniority}")
    return score_ats(
        resume,
        targets,
        weights=weights,
        target_role_family=role_family,
        resume_id=resume_id,
    )


def _component(
    component: ATSComponent,
    weight: int,
    score: float,
    evidence: list[str],
) -> ATSComponentScore:
    normalized = clamp_score(score)
    return ATSComponentScore(
        component=component,
        weight=weight,
        score=normalized,
        weighted_score=round(normalized * weight / 100, 2),
        evidence=evidence,
    )


def _resolve_role_family(
    target_jds: Sequence[JobDescription],
    supplied: RoleFamily | None,
) -> RoleFamily:
    if supplied is not None:
        return supplied
    families = {jd.role_family for jd in target_jds}
    if len(families) == 1:
        return next(iter(families))
    if not families:
        raise ValueError("target_role_family is required when target_jds is empty")
    raise ValueError("target JDs must belong to one role family")


def _parsing_score(resume: ResumeParse) -> tuple[float, list[str]]:
    codes = Counter(warning.code for warning in resume.warnings)
    score = 100.0
    score -= 70 * codes["SCANNED_PDF"]
    score -= 40 * codes["LOW_TEXT_QUALITY"]
    score -= 20 * codes["MULTI_COLUMN_LAYOUT"]
    score -= min(15, 5 * codes["UNPARSED_DATE_RANGE"])
    score -= min(21, 7 * codes["UNPARSED_ENTRY"])

    evidence = [f"Parser confidence {resume.confidence:.2f}"]
    if codes["SCANNED_PDF"]:
        evidence.append("Scanned/image-only PDF limits reliable extraction")
    if codes["LOW_TEXT_QUALITY"]:
        evidence.append("Low text quality was detected")
    if codes["MULTI_COLUMN_LAYOUT"]:
        evidence.append("Multi-column layout may confuse reading order")
    if codes["UNPARSED_DATE_RANGE"] or codes["UNPARSED_ENTRY"]:
        evidence.append("Some entries or dates could not be normalized")
    if len(evidence) == 1:
        evidence.append("No extraction-blocking warnings")
    return clamp_score(score), evidence


def _section_score(resume: ResumeParse) -> tuple[float, list[str]]:
    present = {
        "experience": bool(resume.experience),
        "education": bool(resume.education),
        "skills": bool(resume.skills),
        "projects": bool(resume.projects),
        "summary": bool(resume.summary),
        "certifications": bool(resume.certifications),
        "achievements": bool(resume.achievements),
    }
    score = sum(points for name, points in _SECTION_POINTS if present[name])
    found = [name for name, _ in _SECTION_POINTS if present[name]]
    missing = [name for name, _ in _SECTION_POINTS if not present[name]]
    evidence = [f"Found sections: {', '.join(found) if found else 'none'}"]
    if missing:
        evidence.append(f"Missing sections: {', '.join(missing)}")
    return clamp_score(score), evidence


def _contact_score(resume: ResumeParse) -> tuple[float, list[str]]:
    values = {
        "name": bool(resume.contact.name),
        "email": bool(resume.contact.email),
        "phone": bool(resume.contact.phone),
        "location": bool(resume.contact.location),
        "links": bool(resume.contact.links),
    }
    score = sum(points for name, points in _CONTACT_POINTS if values[name])
    found = [name for name, _ in _CONTACT_POINTS if values[name]]
    missing = [name for name, _ in _CONTACT_POINTS if not values[name]]
    evidence = [f"Contact fields found: {', '.join(found) if found else 'none'}"]
    if missing:
        evidence.append(f"Missing contact fields: {', '.join(missing)}")
    return clamp_score(score), evidence


def _coverage_score(
    required: Sequence[str],
    preferred: Sequence[str],
    matched_required: Sequence[str],
    matched_preferred: Sequence[str],
) -> tuple[float, list[str]]:
    if not required and not preferred:
        return 0.0, ["No target skills were supplied by the selected JDs"]

    required_ratio = len(matched_required) / len(required) if required else 0.0
    preferred_ratio = len(matched_preferred) / len(preferred) if preferred else 0.0
    if required and preferred:
        score = 100 * (0.8 * required_ratio + 0.2 * preferred_ratio)
    elif required:
        score = 100 * required_ratio
    else:
        score = 100 * preferred_ratio

    evidence: list[str] = []
    if required:
        evidence.append(f"Matched {len(matched_required)}/{len(required)} required skills")
    else:
        evidence.append("No required skills specified")
    if preferred:
        evidence.append(f"Matched {len(matched_preferred)}/{len(preferred)} preferred skills")
    else:
        evidence.append("No preferred skills specified")
    return clamp_score(score), evidence


def _relevance_score(
    resume: ResumeParse,
    matched_required: Sequence[str],
    matched_preferred: Sequence[str],
) -> tuple[float, list[str]]:
    target = list(matched_required) or list(matched_preferred)
    if not target:
        return 0.0, ["No target skills matched, so placement cannot be evaluated"]

    contextual = {skill_id for entry in resume.experience for skill_id in entry.skills} | {
        skill_id for project in resume.projects for skill_id in project.skills
    }
    sections = {mention.skill_id: mention.source_section for mention in resume.skills}

    values: list[float] = []
    counts = Counter[str]()
    for skill_id in target:
        if skill_id in contextual:
            value = 100.0
            counts["experience_or_projects"] += 1
        elif sections.get(skill_id) == "summary":
            value = 80.0
            counts["summary"] += 1
        elif sections.get(skill_id) == "skills":
            value = 60.0
            counts["skills_section"] += 1
        else:
            value = 40.0
            counts["other_section"] += 1
        values.append(value)

    score = sum(values) / len(values)
    evidence = [
        f"{counts['experience_or_projects']} matched skills appear in experience or projects",
        f"{counts['summary']} appear in the summary",
        f"{counts['skills_section']} appear only in the skills section",
    ]
    if counts["other_section"]:
        evidence.append(f"{counts['other_section']} appear only in other sections")
    return clamp_score(score), evidence


def _formatting_score(resume: ResumeParse) -> tuple[float, list[str]]:
    if resume.page_count is not None:
        score = {1: 100.0, 2: 85.0, 3: 60.0}.get(resume.page_count, 40.0)
        evidence = [f"Page count: {resume.page_count}"]
    else:
        item_count = len(resume.experience) + len(resume.projects) + len(resume.education)
        if item_count == 0:
            score = 40.0
        elif item_count <= 5:
            score = 90.0
        elif item_count <= 7:
            score = 80.0
        else:
            score = 65.0
        evidence = [
            f"Page count unavailable; estimated from {item_count} "
            "experience/project/education entries"
        ]

    bullets = sum(len(entry.bullets) for entry in resume.experience)
    bullets += sum(len(project.bullets) for project in resume.projects)
    if bullets == 0:
        score -= 30
        evidence.append("No experience or project bullets found")
    elif bullets < 3:
        score -= 15
        evidence.append(f"Only {bullets} experience/project bullets")
    elif bullets > 20:
        score -= 10
        evidence.append(f"{bullets} experience/project bullets may be too dense")
    else:
        evidence.append(f"{bullets} experience/project bullets")
    return clamp_score(score), evidence


def _bullet_score(resume: ResumeParse) -> tuple[float, list[str]]:
    bullets = [bullet for entry in resume.experience for bullet in entry.bullets]
    bullets.extend(bullet for project in resume.projects for bullet in project.bullets)
    if not bullets:
        return 0.0, ["No experience or project bullets found"]

    action_rate = sum(bullet.has_action_verb for bullet in bullets) / len(bullets)
    metric_rate = sum(bullet.has_metric for bullet in bullets) / len(bullets)
    length_values = [
        100.0 if 8 <= bullet.word_count <= 30 else 70.0 if 5 <= bullet.word_count <= 40 else 30.0
        for bullet in bullets
    ]
    length_score = sum(length_values) / len(length_values)
    score = 0.4 * action_rate * 100 + 0.3 * metric_rate * 100 + 0.3 * length_score
    evidence = [
        f"{sum(bullet.has_action_verb for bullet in bullets)}/{len(bullets)} bullets start "
        "with an action verb",
        f"{sum(bullet.has_metric for bullet in bullets)}/{len(bullets)} bullets include a metric",
        f"Average bullet length quality: {length_score:.0f}/100",
    ]
    return clamp_score(score), evidence
