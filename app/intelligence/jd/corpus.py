"""Load and validate the curated market corpus before any database write."""

from collections import Counter
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.common import ROLE_FAMILIES, RoleFamily, Seniority
from app.schemas.jd import CorpusManifest, JobDescription

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = PROJECT_ROOT / "data" / "jds" / "corpus-v1.jsonl"

EXPECTED_TOTAL = 96
EXPECTED_PER_FAMILY = 8
EXPECTED_PER_SENIORITY = {
    Seniority.JUNIOR: 2,
    Seniority.MID: 4,
    Seniority.SENIOR: 2,
}
MAX_EXCERPT_CHARS = 800
PLACEHOLDER_HOSTS = {"example.com", "localhost", "127.0.0.1"}


class CorpusValidationError(ValueError):
    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__("; ".join(issues))


def load_corpus(path: Path | str = CORPUS_PATH) -> list[JobDescription]:
    corpus_path = Path(path)
    if not corpus_path.exists():
        raise CorpusValidationError([f"corpus file not found: {corpus_path}"])

    entries: list[JobDescription] = []
    issues: list[str] = []
    for line_number, line in enumerate(corpus_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entries.append(JobDescription.model_validate_json(line))
        except ValidationError as exc:
            issues.append(f"line {line_number}: {_format_validation_error(exc)}")

    if issues:
        raise CorpusValidationError(issues)
    return entries


def validate_corpus(
    entries: list[JobDescription],
    *,
    taxonomy: Taxonomy | None = None,
    expected_version: str | None = None,
) -> CorpusManifest:
    """Validate the full public corpus and return its manifest.

    The function reports every issue it can find instead of silently accepting a
    partially correct corpus. Ingestion calls this before touching MongoDB.
    """

    if not entries:
        raise CorpusValidationError(["corpus is empty"])

    taxonomy = taxonomy or get_taxonomy()
    issues: list[str] = []
    today = date.today()

    if len(entries) != EXPECTED_TOTAL:
        issues.append(f"expected {EXPECTED_TOTAL} entries, found {len(entries)}")

    versions = {entry.corpus_version for entry in entries}
    if len(versions) != 1:
        issues.append(f"corpus versions are mixed: {sorted(versions)}")
    elif expected_version is not None and versions != {expected_version}:
        issues.append(f"expected corpus version {expected_version}, found {sorted(versions)}")

    ids = Counter(entry.id for entry in entries)
    duplicate_ids = sorted(entry_id for entry_id, count in ids.items() if count > 1)
    if duplicate_ids:
        issues.append(f"duplicate ids: {duplicate_ids}")

    urls = Counter(str(entry.source_url) for entry in entries)
    duplicate_urls = sorted(url for url, count in urls.items() if count > 1)
    if duplicate_urls:
        issues.append(f"duplicate source urls: {duplicate_urls}")

    fingerprints = Counter((entry.company, entry.role, entry.location) for entry in entries)
    duplicate_roles = sorted(
        f"{company} / {role} / {location}"
        for (company, role, location), count in fingerprints.items()
        if count > 1
    )
    if duplicate_roles:
        issues.append(f"duplicate company-role-location entries: {duplicate_roles}")

    by_family: Counter[RoleFamily] = Counter()
    by_seniority: Counter[Seniority] = Counter()
    for entry in entries:
        by_family[entry.role_family] += 1
        by_seniority[entry.seniority] += 1

        if not entry.verified:
            issues.append(f"{entry.id}: entry is not verified")
        if entry.collected_at > today:
            issues.append(f"{entry.id}: collected_at is in the future")
        if not 40 <= len(entry.raw_text) <= MAX_EXCERPT_CHARS:
            issues.append(
                f"{entry.id}: excerpt must be 40-{MAX_EXCERPT_CHARS} characters, "
                f"found {len(entry.raw_text)}"
            )
        if entry.source_url is None:
            issues.append(f"{entry.id}: curated entries need a source_url")
        elif entry.source_url.scheme != "https":
            issues.append(f"{entry.id}: source_url must use https")
        elif entry.source_url.host in PLACEHOLDER_HOSTS:
            issues.append(f"{entry.id}: source_url uses a placeholder host")

        required = set(entry.requirements.required_skills)
        preferred = set(entry.requirements.preferred_skills)
        unknown = sorted((required | preferred) - set(taxonomy.by_id))
        if unknown:
            issues.append(f"{entry.id}: unknown taxonomy skill ids: {unknown}")
        overlap = sorted(required & preferred)
        if overlap:
            issues.append(f"{entry.id}: skills are both required and preferred: {overlap}")

    for family in ROLE_FAMILIES:
        count = by_family[family]
        if count != EXPECTED_PER_FAMILY:
            issues.append(f"{family.value}: expected {EXPECTED_PER_FAMILY} entries, found {count}")
        for seniority, expected in EXPECTED_PER_SENIORITY.items():
            actual = sum(
                1
                for entry in entries
                if entry.role_family == family and entry.seniority == seniority
            )
            if actual != expected:
                issues.append(
                    f"{family.value}/{seniority.value}: expected {expected} entries, found {actual}"
                )

    for seniority, expected in EXPECTED_PER_SENIORITY.items():
        expected_total = expected * len(ROLE_FAMILIES)
        if by_seniority[seniority] != expected_total:
            issues.append(
                f"{seniority.value}: expected {expected_total} entries, "
                f"found {by_seniority[seniority]}"
            )

    if issues:
        raise CorpusValidationError(issues)

    return CorpusManifest(
        corpus_version=next(iter(versions)),
        generated_at=today,
        total=len(entries),
        by_family=dict(by_family),
        by_seniority=dict(by_seniority),
    )


def load_and_validate_corpus(
    path: Path | str = CORPUS_PATH,
    *,
    taxonomy: Taxonomy | None = None,
    expected_version: str | None = None,
) -> tuple[list[JobDescription], CorpusManifest]:
    entries = load_corpus(path)
    manifest = validate_corpus(
        entries,
        taxonomy=taxonomy,
        expected_version=expected_version,
    )
    return entries, manifest


def _format_validation_error(error: ValidationError) -> str:
    parts: list[str] = []
    for detail in error.errors():
        location = ".".join(str(item) for item in detail["loc"])
        parts.append(f"{location}: {detail['msg']}")
    return "; ".join(parts)
