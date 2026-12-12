"""Read-only role and job catalog backed by the committed corpus file."""

from collections import Counter
from functools import lru_cache

from app.intelligence.jd.corpus import CORPUS_PATH, load_corpus
from app.intelligence.jd.extraction import make_excerpt
from app.intelligence.scoring import build_role_insights
from app.schemas.api import JobSummary, RoleSummary
from app.schemas.common import RoleFamily, Seniority
from app.schemas.jd import JobDescription

ROLE_META: dict[RoleFamily, tuple[str, str]] = {
    RoleFamily.BACKEND: (
        "Backend Engineering",
        "APIs, services, databases, and server-side systems.",
    ),
    RoleFamily.FRONTEND: (
        "Frontend Engineering",
        "React, TypeScript, UI architecture, and accessibility.",
    ),
    RoleFamily.FULLSTACK: (
        "Full-Stack Engineering",
        "End-to-end web product work across client and server.",
    ),
    RoleFamily.MOBILE: (
        "Mobile Engineering",
        "iOS, Android, and cross-platform app development.",
    ),
    RoleFamily.DATA_ENGINEERING: (
        "Data Engineering",
        "Pipelines, warehouses, streaming, and data platforms.",
    ),
    RoleFamily.DATA_SCIENCE: (
        "Data Science",
        "Analytics, experimentation, and classical machine learning.",
    ),
    RoleFamily.AI_ML: (
        "AI / ML Engineering",
        "ML systems, LLM applications, and model operations.",
    ),
    RoleFamily.DEVOPS_CLOUD: (
        "DevOps & Cloud",
        "SRE, platform engineering, infrastructure, and cloud.",
    ),
    RoleFamily.CYBERSECURITY: (
        "Cybersecurity",
        "AppSec, security engineering, and risk management.",
    ),
    RoleFamily.QA_AUTOMATION: (
        "QA Automation",
        "Test automation, quality engineering, and release confidence.",
    ),
    RoleFamily.EMBEDDED_IOT: (
        "Embedded & IoT",
        "Firmware, embedded systems, and connected devices.",
    ),
    RoleFamily.IT_NETWORK: (
        "IT & Networking",
        "Systems administration, networking, and IT operations.",
    ),
}

_SENIORITY_ORDER = {Seniority.JUNIOR: 0, Seniority.MID: 1, Seniority.SENIOR: 2}


@lru_cache(maxsize=1)
def corpus_entries() -> tuple[JobDescription, ...]:
    return tuple(load_corpus(CORPUS_PATH))


@lru_cache(maxsize=1)
def role_summaries() -> tuple[RoleSummary, ...]:
    entries = corpus_entries()
    summaries: list[RoleSummary] = []
    for family in RoleFamily:
        family_entries = [entry for entry in entries if entry.role_family == family]
        label, description = ROLE_META[family]
        insights = build_role_insights(family, entries, top_n=4)
        summaries.append(
            RoleSummary(
                role_family=family,
                label=label,
                description=description,
                total=len(family_entries),
                by_seniority=dict(Counter(entry.seniority for entry in family_entries)),
                top_required_skills=[skill.name for skill in insights.top_required_skills],
            )
        )
    return tuple(summaries)


def get_job(jd_id: str) -> JobDescription | None:
    return next((entry for entry in corpus_entries() if entry.id == jd_id), None)


def list_jobs(
    family: RoleFamily,
    seniority: Seniority | None = None,
) -> list[JobSummary]:
    entries = [
        entry
        for entry in corpus_entries()
        if entry.role_family == family and (seniority is None or entry.seniority == seniority)
    ]
    entries.sort(key=lambda entry: (_SENIORITY_ORDER[entry.seniority], entry.company))
    return [job_summary(entry) for entry in entries]


def job_summary(entry: JobDescription) -> JobSummary:
    return JobSummary(
        id=entry.id,
        company=entry.company,
        role=entry.role,
        role_family=entry.role_family,
        seniority=entry.seniority,
        location=entry.location,
        work_mode=entry.work_mode,
        source_url=entry.source_url,
        required_skills=entry.requirements.required_skills,
        preferred_skills=entry.requirements.preferred_skills,
        min_years_experience=entry.requirements.min_years_experience,
        education_level=entry.requirements.education_level,
        source=entry.source,
        apply_url=entry.apply_url,
        publisher=entry.publisher,
        posted_at=entry.posted_at,
        excerpt=make_excerpt(entry.raw_text) if entry.source != "corpus" else None,
    )
