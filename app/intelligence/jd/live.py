"""Turn job-search API results into ``JobDescription`` records.

Everything here is deterministic: skills come from the same taxonomy extraction as the
curated corpus, role family and seniority are inferred from the title and requirements,
and postings that cannot be used for scoring are dropped instead of guessed.
"""

import hashlib
import re
from datetime import UTC, date, datetime
from typing import Any

from pydantic import HttpUrl, ValidationError

from app.intelligence.jd.extraction import extract_jd_requirements, html_to_text
from app.intelligence.taxonomy import Taxonomy
from app.schemas.common import RoleFamily, Seniority, WorkMode
from app.schemas.jd import JDRequirements, JobDescription, JobSource

LIVE_PREFIX = "live_"
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+|\s+[•·▪]\s*")
MIN_DESCRIPTION_CHARS = 200
MAX_DESCRIPTION_CHARS = 20_000

# Title keywords per family, most specific first. Matched at word starts.
_FAMILY_TITLE_KEYWORDS: list[tuple[RoleFamily, tuple[str, ...]]] = [
    (RoleFamily.QA_AUTOMATION, ("qa", "sdet", "test automation", "quality assurance", "tester")),
    (RoleFamily.CYBERSECURITY, ("security", "soc ", "cyber", "penetration", "infosec")),
    (RoleFamily.DEVOPS_CLOUD, ("devops", "sre", "site reliability", "cloud", "platform engineer")),
    (RoleFamily.DATA_ENGINEERING, ("data engineer", "etl", "big data", "analytics engineer")),
    (RoleFamily.AI_ML, ("machine learning", "ml ", "ai ", "artificial intelligence", "llm",
                        "deep learning", "nlp", "computer vision", "genai")),
    (RoleFamily.DATA_SCIENCE, ("data scien", "data analyst", "business analyst", "analytics")),
    (RoleFamily.MOBILE, ("android", "ios", "mobile", "flutter", "react native")),
    (RoleFamily.EMBEDDED_IOT, ("embedded", "firmware", "iot", "vlsi", "hardware")),
    (RoleFamily.IT_NETWORK, ("network", "system admin", "sysadmin", "it support", "helpdesk")),
    (RoleFamily.FULLSTACK, ("full stack", "fullstack", "full-stack", "mern", "mean stack")),
    (RoleFamily.FRONTEND, ("frontend", "front end", "front-end", "ui developer", "react",
                           "angular", "web developer")),
    (RoleFamily.BACKEND, ("backend", "back end", "back-end", "api", "java developer",
                          "python developer", "golang", "node", ".net", "django")),
]  # fmt: skip

_SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|lead|principal|staff|architect|manager|head)\b", re.I)
_JUNIOR_TITLE = re.compile(
    r"\b(intern|internship|trainee|junior|jr\.?|fresher|graduate|entry[- ]level|associate)\b",
    re.I,
)


# Engineering level in the title: "SDE 2", "Software Engineer II", "Developer-3".
_LEVEL_TITLE = re.compile(r"\b(?:sde|swe|engineer|developer)\s*[-–]?\s*(iii|ii|i|[1-3])\b", re.I)
_LEVELS = {"i": Seniority.JUNIOR, "1": Seniority.JUNIOR, "ii": Seniority.MID, "2": Seniority.MID,
           "iii": Seniority.SENIOR, "3": Seniority.SENIOR}  # fmt: skip
# A title must name a technical role before its keywords are trusted: "Area Collection
# Manager (Frontend)" or "Account Director - Agentic AI" are not engineering roles.
_TECH_TITLE = re.compile(
    r"engineer|developer|\bsde|\bswe\b|programmer|architect|scientist|devops|\bsre\b|"
    r"\bqa\b|tester|\btest\b|automation|\bml\b|machine learning|\bdata\b|analyst|security|"
    r"administrator|\bit\b|network|firmware|embedded|technical lead|tech lead|full[- ]?stack",
    re.I,
)
_NON_TECH_TITLE = re.compile(
    r"\bsales\b|account (?:manager|director|executive)|collection|marketing|procurement|"
    r"recruit|talent acquisition|\bhr\b|legal|counsel|finance|accountant|audit|underwrit",
    re.I,
)


def is_tech_title(title: str) -> bool:
    return bool(_TECH_TITLE.search(title)) and not _NON_TECH_TITLE.search(title)


def live_job_id(provider_job_id: str) -> str:
    return LIVE_PREFIX + hashlib.sha256(provider_job_id.encode()).hexdigest()[:20]


def family_from_title(title: str) -> RoleFamily | None:
    lowered = f" {title.casefold()} "
    for family, keywords in _FAMILY_TITLE_KEYWORDS:
        for keyword in keywords:
            if re.search(rf"(?<![a-z0-9]){re.escape(keyword.strip())}", lowered):
                return family
    return None


def family_from_skills(
    skills: list[str], profiles: dict[RoleFamily, set[str]], min_overlap: int = 2
) -> RoleFamily | None:
    """The family whose typical skills (from the curated corpus) overlap most."""

    wanted = set(skills)
    best = max(profiles.items(), key=lambda item: len(item[1] & wanted), default=None)
    if best is None or len(best[1] & wanted) < min_overlap:
        return None
    return best[0]


def infer_seniority(title: str, requirements: JDRequirements) -> Seniority:
    if _SENIOR_TITLE.search(title):
        return Seniority.SENIOR
    if level := _LEVEL_TITLE.search(title):
        return _LEVELS[level.group(1).casefold()]
    if _JUNIOR_TITLE.search(title):
        return Seniority.JUNIOR
    years = requirements.min_years_experience
    if years is None or years < 2:
        return Seniority.JUNIOR
    return Seniority.MID if years < 5 else Seniority.SENIOR


def _location(raw: dict[str, Any]) -> str:
    if raw.get("job_location"):
        return str(raw["job_location"])
    parts = [raw.get("job_city"), raw.get("job_state"), raw.get("job_country")]
    joined = ", ".join(str(part) for part in parts if part)
    return joined or ("Remote" if raw.get("job_is_remote") else "Not specified")


def _posted_at(raw: dict[str, Any]) -> datetime | None:
    value = raw.get("job_posted_at_datetime_utc")
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    timestamp = raw.get("job_posted_at_timestamp")
    if isinstance(timestamp, int | float):
        return datetime.fromtimestamp(timestamp, tz=UTC)
    return None


def _highlights(raw: dict[str, Any], key: str) -> list[str]:
    highlights = raw.get("job_highlights") or {}
    values = highlights.get(key) if isinstance(highlights, dict) else None
    return [str(item).strip() for item in values or [] if str(item).strip()][:15]


def build_job(
    *,
    job_id: str,
    title: str,
    company: str,
    description: str,
    taxonomy: Taxonomy,
    location: str = "Not specified",
    url: str | None = None,
    apply_url: str | None = None,
    source: JobSource = "live",
    remote: bool = False,
    publisher: str | None = None,
    posted_at: datetime | None = None,
    qualifications: list[str] | None = None,
    responsibilities: list[str] | None = None,
    family_hint: RoleFamily | None = None,
    seniority_hint: Seniority | None = None,
    family_profiles: dict[RoleFamily, set[str]] | None = None,
    min_chars: int = MIN_DESCRIPTION_CHARS,
) -> JobDescription | None:
    """Raw posting text → JobDescription, or None when it is unusable for scoring.

    Shared by every source (job-search API, company career pages, uploaded JDs) so
    skills always come from the same taxonomy extraction. Unusable means: no title, a
    description too short to analyze, or no taxonomy skills (scores would be
    meaningless).
    """

    title = title.strip()
    description = html_to_text(description)[:MAX_DESCRIPTION_CHARS]
    if not title or len(description) < min_chars:
        return None

    qualifications = qualifications or []
    responsibilities = responsibilities or []
    # Sentence-level blocks: provider descriptions are often one long paragraph, and a
    # single "is a plus" would otherwise mark every skill in it as preferred.
    sentences = [part.strip() for part in _SENTENCE_SPLIT.split(description) if part.strip()]
    analyzed = "\n\n".join([*sentences, *qualifications])
    requirements = extract_jd_requirements(analyzed, taxonomy)
    if not requirements.required_skills and not requirements.preferred_skills:
        return None
    requirements = requirements.model_copy(
        update={"qualifications": qualifications, "responsibilities": responsibilities}
    )

    # Title first; then the family the user searched for; then skill overlap.
    all_skills = [*requirements.required_skills, *requirements.preferred_skills]
    family = (
        family_from_title(title)
        or family_hint
        or family_from_skills(all_skills, family_profiles or {})
    )
    if family is None:
        return None
    seniority = infer_seniority(title, requirements)
    titled = (
        _SENIOR_TITLE.search(title) or _LEVEL_TITLE.search(title) or _JUNIOR_TITLE.search(title)
    )
    if seniority_hint is not None and not titled:
        seniority = seniority_hint

    if remote:
        work_mode = WorkMode.REMOTE
    elif re.search(r"\bhybrid\b", description, re.I):
        work_mode = WorkMode.HYBRID
    elif re.search(r"\bremote\b", location, re.I):
        work_mode = WorkMode.REMOTE
    else:
        work_mode = WorkMode.ONSITE

    try:
        return JobDescription(
            id=job_id,
            source_url=HttpUrl(url) if url else None,
            source_title=title,
            company=company.strip() or "Unknown company",
            role=title,
            role_family=family,
            seniority=seniority,
            location=location.strip() or "Not specified",
            work_mode=work_mode,
            collected_at=date.today(),
            corpus_version="0.0.0",
            raw_text=description,
            requirements=requirements,
            source=source,
            apply_url=apply_url or url,
            publisher=publisher,
            posted_at=posted_at,
        )
    except ValidationError:
        return None


def normalize_posting(
    raw: dict[str, Any],
    taxonomy: Taxonomy,
    *,
    family_hint: RoleFamily | None = None,
    seniority_hint: Seniority | None = None,
    family_profiles: dict[RoleFamily, set[str]] | None = None,
) -> JobDescription | None:
    """One JSearch result → JobDescription (see ``build_job``)."""

    provider_id = raw.get("job_id")
    link = raw.get("job_apply_link") or raw.get("job_google_link")
    if not provider_id or not link:
        return None
    return build_job(
        job_id=live_job_id(str(provider_id)),
        title=str(raw.get("job_title") or ""),
        company=str(raw.get("employer_name") or ""),
        description=str(raw.get("job_description") or ""),
        taxonomy=taxonomy,
        location=_location(raw),
        url=str(link),
        apply_url=str(raw.get("job_apply_link") or link),
        remote=bool(raw.get("job_is_remote")),
        publisher=raw.get("job_publisher"),
        posted_at=_posted_at(raw),
        qualifications=_highlights(raw, "Qualifications"),
        responsibilities=_highlights(raw, "Responsibilities"),
        family_hint=family_hint,
        seniority_hint=seniority_hint,
        family_profiles=family_profiles,
    )


def extract_results(payload: Any) -> list[dict[str, Any]]:
    """Job list from either known response envelope.

    ``/search`` returns ``{"data": [jobs]}``; ``/search-v2`` returns ``{"data": {"jobs"
    or similar: [jobs], "cursor": ...}}``.
    """

    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("jobs", "data", "results", "items"):
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
    return []
