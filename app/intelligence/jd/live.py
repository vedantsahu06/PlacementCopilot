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
from app.schemas.jd import JDRequirements, JobDescription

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
    if _JUNIOR_TITLE.search(title):
        return Seniority.JUNIOR
    years = requirements.min_years_experience
    if years is None or years < 2:
        return Seniority.JUNIOR
    return Seniority.MID if years < 5 else Seniority.SENIOR


def _work_mode(raw: dict[str, Any], text: str) -> WorkMode:
    if raw.get("job_is_remote"):
        return WorkMode.REMOTE
    return WorkMode.HYBRID if re.search(r"\bhybrid\b", text, re.I) else WorkMode.ONSITE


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


def normalize_posting(
    raw: dict[str, Any],
    taxonomy: Taxonomy,
    *,
    family_hint: RoleFamily | None = None,
    seniority_hint: Seniority | None = None,
    family_profiles: dict[RoleFamily, set[str]] | None = None,
) -> JobDescription | None:
    """One provider result → JobDescription, or None when it is unusable for scoring.

    Unusable means: no ID, title, or link; a description too short to analyze; or no
    taxonomy skills found (scores would be meaningless).
    """

    provider_id = raw.get("job_id")
    title = str(raw.get("job_title") or "").strip()
    link = raw.get("job_apply_link") or raw.get("job_google_link")
    description = html_to_text(str(raw.get("job_description") or ""))[:MAX_DESCRIPTION_CHARS]
    if not provider_id or not title or not link or len(description) < MIN_DESCRIPTION_CHARS:
        return None

    qualifications = _highlights(raw, "Qualifications")
    responsibilities = _highlights(raw, "Responsibilities")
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
    titled = _SENIOR_TITLE.search(title) or _JUNIOR_TITLE.search(title)
    if seniority_hint is not None and not titled:
        seniority = seniority_hint

    try:
        return JobDescription(
            id=live_job_id(str(provider_id)),
            source_url=HttpUrl(str(link)),
            source_title=title,
            company=str(raw.get("employer_name") or "Unknown company"),
            role=title,
            role_family=family,
            seniority=seniority,
            location=_location(raw),
            work_mode=_work_mode(raw, description),
            collected_at=date.today(),
            corpus_version="0.0.0",
            raw_text=description,
            requirements=requirements,
            source="live",
            apply_url=str(raw.get("job_apply_link") or link),
            publisher=raw.get("job_publisher"),
            posted_at=_posted_at(raw),
        )
    except ValidationError:
        return None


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
