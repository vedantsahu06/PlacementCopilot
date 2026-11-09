"""Deterministic candidate-to-JD matching.

No language model contributes to this score. Every dimension is computed from
the structured resume parse and the structured JD requirements, and the report
records evidence for each number.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.intelligence.scoring.common import (
    clamp_score,
    education_fit_score,
    estimate_experience_years,
    experience_fit_score,
    infer_seniority,
    resume_education_level,
    resume_skill_ids,
    seniority_alignment_score,
    target_skills_for_match,
)
from app.schemas.common import Seniority
from app.schemas.jd import JobDescription
from app.schemas.match import (
    MatchComponentScore,
    MatchDimension,
    MatchReport,
    MatchWeights,
)
from app.schemas.resume import ResumeParse

_STRENGTH_THRESHOLD = 75.0
_PROJECT_GAP_THRESHOLD = 50.0


@dataclass(frozen=True, slots=True)
class _MatchContext:
    resume: ResumeParse
    required: list[str]
    matched_required: list[str]
    preferred: list[str]
    matched_preferred: list[str]
    years: float
    required_years: float | None
    education_level: str | None
    required_education: str | None
    seniority: Seniority
    target_seniority: Seniority
    project_skills: frozenset[str]
    components: tuple[MatchComponentScore, ...]

    def score(self, dimension: MatchDimension) -> float:
        return next(
            component.score for component in self.components if component.dimension == dimension
        )

    def missing_required(self) -> list[str]:
        return [skill_id for skill_id in self.required if skill_id not in self.matched_required]

    def missing_preferred(self) -> list[str]:
        return [skill_id for skill_id in self.preferred if skill_id not in self.matched_preferred]

    def required_in_projects(self) -> list[str]:
        return [skill_id for skill_id in self.required if skill_id in self.project_skills]

    def preferred_in_projects(self) -> list[str]:
        return [skill_id for skill_id in self.preferred if skill_id in self.project_skills]


def score_match(
    resume: ResumeParse,
    target_jd: JobDescription,
    *,
    weights: MatchWeights | None = None,
    resume_id: str | None = None,
    as_of: date | None = None,
) -> MatchReport:
    """Score one parsed resume against one job description.

    ``as_of`` pins the current-date calculation used by open-ended experience
    entries, keeping repeated runs and tests reproducible.
    """

    weights = weights or MatchWeights()
    resume_skills = set(resume_skill_ids(resume))
    required, preferred = target_skills_for_match(target_jd)

    matched_required = [skill_id for skill_id in required if skill_id in resume_skills]
    matched_preferred = [skill_id for skill_id in preferred if skill_id in resume_skills]

    years = estimate_experience_years(resume.experience, as_of=as_of)
    education_level = resume_education_level(resume.education)
    seniority = infer_seniority(resume.experience, years)
    required_years = target_jd.requirements.min_years_experience

    components = (
        _component(
            MatchDimension.REQUIRED_SKILLS,
            weights.required_skills,
            *_required_skill_score(required, matched_required),
        ),
        _component(
            MatchDimension.PREFERRED_SKILLS,
            weights.preferred_skills,
            *_preferred_skill_score(preferred, matched_preferred),
        ),
        _component(
            MatchDimension.EXPERIENCE,
            weights.experience,
            *_experience_score(years, required_years),
        ),
        _component(
            MatchDimension.EDUCATION,
            weights.education,
            *_education_score(education_level, target_jd.requirements.education_level),
        ),
        _component(
            MatchDimension.PROJECT_RELEVANCE,
            weights.project_relevance,
            *_project_relevance_score(resume, required, preferred),
        ),
        _component(
            MatchDimension.SENIORITY,
            weights.seniority,
            *_seniority_score(seniority, target_jd.seniority),
        ),
    )

    context = _MatchContext(
        resume=resume,
        required=required,
        matched_required=matched_required,
        preferred=preferred,
        matched_preferred=matched_preferred,
        years=years,
        required_years=required_years,
        education_level=education_level,
        required_education=target_jd.requirements.education_level,
        seniority=seniority,
        target_seniority=target_jd.seniority,
        project_skills=frozenset(
            skill_id for project in resume.projects for skill_id in project.skills
        ),
        components=components,
    )

    return MatchReport(
        resume_id=resume_id or resume.resume_id or resume.filename,
        target_jd_id=target_jd.id,
        target_role_family=target_jd.role_family,
        target_seniority=target_jd.seniority,
        weights=weights,
        components=list(components),
        total_score=round(sum(component.weighted_score for component in components), 2),
        matched_skills=[*matched_required, *matched_preferred],
        missing_required_skills=context.missing_required(),
        missing_preferred_skills=context.missing_preferred(),
        strengths=_strengths(context),
        gaps=_gaps(context),
        resume_years_experience=years,
    )


def _component(
    dimension: MatchDimension,
    weight: int,
    score: float,
    evidence: list[str],
) -> MatchComponentScore:
    normalized = clamp_score(score)
    return MatchComponentScore(
        dimension=dimension,
        weight=weight,
        score=normalized,
        weighted_score=round(normalized * weight / 100, 2),
        evidence=evidence,
    )


def _required_skill_score(
    required: Sequence[str],
    matched: Sequence[str],
) -> tuple[float, list[str]]:
    if not required:
        return 100.0, ["The JD lists no required skills"]
    score = 100.0 * len(matched) / len(required)
    matched_set = set(matched)
    missing = [skill_id for skill_id in required if skill_id not in matched_set]
    evidence = [f"Matched {len(matched)}/{len(required)} required skills"]
    if matched:
        evidence.append(f"Matched required: {', '.join(matched)}")
    if missing:
        evidence.append(f"Missing required: {', '.join(missing)}")
    return clamp_score(score), evidence


def _preferred_skill_score(
    preferred: Sequence[str],
    matched: Sequence[str],
) -> tuple[float, list[str]]:
    if not preferred:
        return 100.0, ["The JD lists no preferred skills"]
    score = 100.0 * len(matched) / len(preferred)
    matched_set = set(matched)
    missing = [skill_id for skill_id in preferred if skill_id not in matched_set]
    evidence = [f"Matched {len(matched)}/{len(preferred)} preferred skills"]
    if matched:
        evidence.append(f"Matched preferred: {', '.join(matched)}")
    if missing:
        evidence.append(f"Missing preferred: {', '.join(missing)}")
    return clamp_score(score), evidence


def _experience_score(
    resume_years: float,
    required_years: float | None,
) -> tuple[float, list[str]]:
    if required_years is None or required_years <= 0:
        return 100.0, ["The JD does not set a minimum experience requirement"]
    return (
        experience_fit_score(resume_years, required_years),
        [f"Resume experience {resume_years:.2f} years vs JD minimum {required_years:.2f} years"],
    )


def _education_score(
    resume_level: str | None,
    required_level: str | None,
) -> tuple[float, list[str]]:
    if required_level is None:
        return 100.0, ["The JD does not set an education requirement"]
    if resume_level is None:
        return 0.0, [f"Resume education level unknown vs JD requirement {required_level}"]
    score = education_fit_score(resume_level, required_level)
    return score, [f"Resume education {resume_level} vs JD requirement {required_level}"]


def _project_relevance_score(
    resume: ResumeParse,
    required: Sequence[str],
    preferred: Sequence[str],
) -> tuple[float, list[str]]:
    if not required and not preferred:
        return 0.0, ["The JD lists no target skills for project comparison"]

    project_skills = {skill_id for project in resume.projects for skill_id in project.skills}
    if not project_skills:
        return 0.0, ["No skills were found in the resume projects"]

    required_in_projects = [skill_id for skill_id in required if skill_id in project_skills]
    preferred_in_projects = [skill_id for skill_id in preferred if skill_id in project_skills]
    if required and preferred:
        score = 100 * (
            0.8 * len(required_in_projects) / len(required)
            + 0.2 * len(preferred_in_projects) / len(preferred)
        )
    elif required:
        score = 100 * len(required_in_projects) / len(required)
    else:
        score = 100 * len(preferred_in_projects) / len(preferred)

    evidence = [
        f"Projects demonstrate {len(required_in_projects)}/{len(required)} required and "
        f"{len(preferred_in_projects)}/{len(preferred)} preferred skills"
    ]
    matched = [*required_in_projects, *preferred_in_projects]
    if matched:
        evidence.append(f"Project evidence: {', '.join(matched)}")
    return clamp_score(score), evidence


def _seniority_score(
    resume_seniority: Seniority,
    target_seniority: Seniority,
) -> tuple[float, list[str]]:
    return (
        seniority_alignment_score(resume_seniority, target_seniority),
        [f"Resume seniority {resume_seniority.value} vs JD seniority {target_seniority.value}"],
    )


def _strengths(context: _MatchContext) -> list[str]:
    strengths: list[str] = []

    if context.required and context.score(MatchDimension.REQUIRED_SKILLS) >= _STRENGTH_THRESHOLD:
        strengths.append(
            f"Strong required-skill coverage "
            f"({len(context.matched_required)}/{len(context.required)})"
        )
    if context.preferred and context.score(MatchDimension.PREFERRED_SKILLS) >= _STRENGTH_THRESHOLD:
        strengths.append(
            f"Strong preferred-skill coverage "
            f"({len(context.matched_preferred)}/{len(context.preferred)})"
        )
    if (
        context.required_years is not None
        and context.required_years > 0
        and context.years >= context.required_years
    ):
        strengths.append(
            f"Experience meets the JD minimum "
            f"({context.years:.2f} vs {context.required_years:.2f} years)"
        )
    if (
        context.required_education is not None
        and context.education_level is not None
        and context.score(MatchDimension.EDUCATION) >= 100.0
    ):
        strengths.append(f"Education requirement met ({context.education_level})")
    if (
        context.resume.projects
        and context.score(MatchDimension.PROJECT_RELEVANCE) >= _STRENGTH_THRESHOLD
    ):
        strengths.append("Projects show strong evidence of the JD's target skills")
    if context.seniority == context.target_seniority:
        strengths.append(f"Seniority aligns with the JD ({context.seniority.value})")
    return strengths


def _gaps(context: _MatchContext) -> list[str]:
    gaps: list[str] = []

    missing_required = context.missing_required()
    if missing_required:
        gaps.append(f"Missing required skills: {', '.join(missing_required)}")
    missing_preferred = context.missing_preferred()
    if missing_preferred:
        gaps.append(f"Missing preferred skills: {', '.join(missing_preferred)}")
    if (
        context.required_years is not None
        and context.required_years > 0
        and context.years < context.required_years
    ):
        gaps.append(
            f"Experience gap: {context.years:.2f} years vs "
            f"{context.required_years:.2f} years required"
        )
    if context.required_education is not None:
        if context.education_level is None:
            gaps.append(
                f"Education level could not be determined; JD asks for {context.required_education}"
            )
        elif context.score(MatchDimension.EDUCATION) < 100.0:
            gaps.append(
                f"Education gap: {context.education_level} vs {context.required_education} required"
            )
    if not context.resume.projects:
        gaps.append("No projects were found to demonstrate target skills")
    elif context.score(MatchDimension.PROJECT_RELEVANCE) < _PROJECT_GAP_THRESHOLD:
        gaps.append(
            "Projects show limited target-skill evidence "
            f"({len(context.required_in_projects())}/{len(context.required)} required, "
            f"{len(context.preferred_in_projects())}/{len(context.preferred)} preferred)"
        )
    if context.seniority != context.target_seniority:
        gaps.append(
            f"Seniority mismatch: resume looks {context.seniority.value}, "
            f"JD is {context.target_seniority.value}"
        )
    return gaps
