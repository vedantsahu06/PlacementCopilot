"""Shared deterministic helpers for ATS, match, and role-insight scoring."""

import re
from collections.abc import Sequence
from datetime import date

from app.intelligence.education import education_rank, highest_education_level
from app.schemas.common import Seniority
from app.schemas.jd import JobDescription
from app.schemas.resume import EducationEntry, ExperienceEntry, ResumeParse


def clamp_score(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def resume_skill_ids(resume: ResumeParse) -> list[str]:
    """Every canonical skill the parser observed, in stable first-seen order."""

    result: list[str] = []
    seen: set[str] = set()
    for skill_id in [mention.skill_id for mention in resume.skills]:
        if skill_id not in seen:
            seen.add(skill_id)
            result.append(skill_id)
    for entry in resume.experience:
        for skill_id in entry.skills:
            if skill_id not in seen:
                seen.add(skill_id)
                result.append(skill_id)
    for project in resume.projects:
        for skill_id in project.skills:
            if skill_id not in seen:
                seen.add(skill_id)
                result.append(skill_id)
    return result


def jd_skill_sets(target_jds: Sequence[JobDescription]) -> tuple[list[str], list[str]]:
    """Union required and preferred skills across the selected JDs."""

    required: list[str] = []
    preferred: list[str] = []
    required_seen: set[str] = set()
    preferred_seen: set[str] = set()
    for jd in target_jds:
        for skill_id in jd.requirements.required_skills:
            if skill_id not in required_seen:
                required_seen.add(skill_id)
                required.append(skill_id)
        for skill_id in jd.requirements.preferred_skills:
            if skill_id not in preferred_seen:
                preferred_seen.add(skill_id)
                preferred.append(skill_id)
    preferred = [skill_id for skill_id in preferred if skill_id not in required_seen]
    return required, preferred


def target_skills_for_match(jd: JobDescription) -> tuple[list[str], list[str]]:
    required = list(dict.fromkeys(jd.requirements.required_skills))
    required_set = set(required)
    preferred = [
        skill_id
        for skill_id in dict.fromkeys(jd.requirements.preferred_skills)
        if skill_id not in required_set
    ]
    return required, preferred


def resume_education_level(education: Sequence[EducationEntry]) -> str | None:
    return highest_education_level(
        " ".join(part for part in (entry.degree, entry.field_of_study) if part)
        for entry in education
    )


def estimate_experience_years(
    experience: Sequence[ExperienceEntry],
    *,
    as_of: date | None = None,
) -> float:
    """Sum non-overlapping experience ranges, including internships and training."""

    today = as_of or date.today()
    intervals: list[tuple[int, int]] = []
    for entry in experience:
        start = _month_index(entry.dates.start)
        if start is None:
            continue
        end: int | None
        if entry.dates.is_current:
            end = today.year * 12 + (today.month - 1)
        else:
            end = _month_index(entry.dates.end)
        if end is None:
            continue
        if end < start:
            continue
        intervals.append((start, end))

    if not intervals:
        return 0.0

    intervals.sort()
    merged: list[list[int]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    months = sum(end - start for start, end in merged)
    return round(months / 12, 2)


def infer_seniority(
    experience: Sequence[ExperienceEntry],
    years: float,
) -> Seniority:
    text = " ".join(entry.title.casefold() for entry in experience)
    if re.search(r"\b(?:senior|sr\.?|lead|principal|staff|architect|head|director)\b", text):
        return Seniority.SENIOR
    if years >= 5:
        return Seniority.SENIOR
    if years >= 2:
        return Seniority.MID
    return Seniority.JUNIOR


def experience_fit_score(resume_years: float, required_years: float | None) -> float:
    if required_years is None or required_years <= 0:
        return 100.0
    return clamp_score(100.0 * resume_years / required_years)


def education_fit_score(resume_level: str | None, required_level: str | None) -> float:
    if required_level is None:
        return 100.0
    difference = education_rank(resume_level) - education_rank(required_level)
    if difference >= 0:
        return 100.0
    if difference == -1:
        return 60.0
    return 0.0


def seniority_alignment_score(resume_level: Seniority, target_level: Seniority) -> float:
    ranks = {Seniority.JUNIOR: 0, Seniority.MID: 1, Seniority.SENIOR: 2}
    difference = abs(ranks[resume_level] - ranks[target_level])
    return {0: 100.0, 1: 65.0}.get(difference, 25.0)


def _month_index(value: str | None) -> int | None:
    if not value:
        return None
    match = re.fullmatch(r"(\d{4})(?:-(\d{2}))?", value)
    if not match:
        return None
    year = int(match.group(1))
    month = int(match.group(2) or 1)
    if not 1 <= month <= 12:
        return None
    return year * 12 + (month - 1)
