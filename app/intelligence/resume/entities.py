"""Deterministic entry extraction for education, experience, and projects."""

import re

from app.intelligence.resume.blocks import Block, make_bullet, split_blocks
from app.intelligence.resume.constants import (
    DEGREE_RE,
    GPA_RE,
    INSTITUTION_RE,
    ROLE_KEYWORDS,
    WORK_MODE_RE,
)
from app.intelligence.resume.dates import looks_like_date, parse_date_range
from app.intelligence.resume.links import URL_RE, extract_links
from app.intelligence.taxonomy import Taxonomy
from app.schemas.common import EmploymentType, WorkMode
from app.schemas.resume import (
    CertificationEntry,
    DateRange,
    EducationEntry,
    ExperienceEntry,
    ParseWarning,
    ProjectEntry,
    ResumeBullet,
)

_HEADER_LABEL_RE = re.compile(r"^(?:company|organization|role|title|position)\s*[:\-]\s*", re.I)
_LOCATION_RE = re.compile(r"^[A-Z][A-Za-z .'-]+,\s*[A-Z][A-Za-z .'-]+$")


def parse_experience(
    lines: list[str], taxonomy: Taxonomy
) -> tuple[list[ExperienceEntry], list[ParseWarning]]:
    entries: list[ExperienceEntry] = []
    warnings: list[ParseWarning] = []
    for block in split_blocks(lines):
        header = _parse_experience_header(block.header_lines)
        if header is None:
            warnings.append(
                ParseWarning(
                    code="UNPARSED_ENTRY",
                    message=f"Could not identify an experience entry near: {_preview(block.text)}",
                )
            )
            continue
        title, company, location, dates = header
        combined = block.text.casefold()
        entry = ExperienceEntry(
            company=company,
            title=title,
            employment_type=_employment_type(combined),
            location=location or None,
            work_mode=_work_mode(combined, location),
            dates=dates or DateRange(),
            bullets=[make_bullet(text) for text in block.bullet_lines],
            skills=taxonomy.skill_ids(block.text),
            raw_text=block.text,
            confidence=_experience_confidence(title, company, dates, block.bullet_lines),
        )
        entries.append(entry)
        if dates is None and any(looks_like_date(line) for line in block.header_lines):
            preview = _preview(block.text)
            warnings.append(
                ParseWarning(
                    code="UNPARSED_DATE_RANGE",
                    message=f"Date text was present but could not be normalized: {preview}",
                )
            )
    return entries, warnings


def parse_education(lines: list[str]) -> tuple[list[EducationEntry], list[ParseWarning]]:
    entries: list[EducationEntry] = []
    warnings: list[ParseWarning] = []
    for block_lines in _split_education_blocks(lines):
        combined = " ".join(block_lines)
        dates = parse_date_range(combined)
        gpa_match = GPA_RE.search(combined)
        parts = _parts_from_lines(block_lines)

        degree_text = next((part for part in parts if DEGREE_RE.search(part)), None)
        institution = next(
            (part for part in parts if INSTITUTION_RE.search(part) and part != degree_text),
            None,
        )
        if institution is None:
            institution = next(
                (
                    part
                    for part in parts
                    if part != degree_text
                    and not DEGREE_RE.search(part)
                    and len(part) > 3
                    and not _is_location(part)
                ),
                None,
            )
        if institution is None and degree_text is None:
            warnings.append(
                ParseWarning(
                    code="UNPARSED_ENTRY",
                    message=f"Could not identify an education entry near: {_preview(combined)}",
                )
            )
            continue
        if institution is None:
            warnings.append(
                ParseWarning(
                    code="UNPARSED_ENTRY",
                    message=f"Education entry has no institution: {_preview(combined)}",
                )
            )
            continue

        degree = _clean_degree(degree_text) if degree_text else None
        field_of_study = _field_of_study(degree_text) if degree_text else None
        location = _education_location(parts, institution, degree_text, field_of_study)
        entries.append(
            EducationEntry(
                institution=institution,
                degree=degree,
                field_of_study=field_of_study,
                location=location,
                dates=dates or DateRange(),
                gpa=gpa_match.group(1) if gpa_match else None,
                confidence=_education_confidence(institution, degree_text, dates),
            )
        )
        if dates is None and looks_like_date(combined):
            warnings.append(
                ParseWarning(
                    code="UNPARSED_DATE_RANGE",
                    message=f"Education date could not be normalized: {_preview(combined)}",
                )
            )
    return entries, warnings


def parse_projects(
    lines: list[str], taxonomy: Taxonomy
) -> tuple[list[ProjectEntry], list[ParseWarning]]:
    entries: list[ProjectEntry] = []
    warnings: list[ParseWarning] = []
    for block in split_blocks(lines):
        if not block.header_lines:
            warnings.append(
                ParseWarning(
                    code="UNPARSED_ENTRY",
                    message=f"Project block has no header: {_preview(block.text)}",
                )
            )
            continue
        dates = parse_date_range(" ".join(block.header_lines))
        first_line = _strip_dates_and_gpa(block.header_lines[0])
        name = _clean_part(re.split(r"[,|·•]", first_line)[0])
        if not name:
            warnings.append(
                ParseWarning(
                    code="UNPARSED_ENTRY",
                    message=f"Could not identify a project name near: {_preview(block.text)}",
                )
            )
            continue
        description = _project_description(block, name)
        entries.append(
            ProjectEntry(
                name=name,
                description=description,
                dates=dates or DateRange(),
                bullets=[make_bullet(text) for text in block.bullet_lines],
                skills=taxonomy.skill_ids(block.text),
                links=extract_links(block.text),
                confidence=_project_confidence(name, block),
            )
        )
    return entries, warnings


def parse_certifications(lines: list[str]) -> list[CertificationEntry]:
    entries: list[CertificationEntry] = []
    seen: set[str] = set()
    for line in lines:
        name = _clean_part(_strip_dates_and_gpa(line))
        if not name or name in seen:
            continue
        seen.add(name)
        issuer: str | None = None
        split = re.split(r"\s+(?:by|from)\s+", name, maxsplit=1, flags=re.IGNORECASE)
        if len(split) == 2:
            name, issuer = split[0].strip(), split[1].strip()
        entries.append(CertificationEntry(name=name, issuer=issuer))
    return entries


def parse_achievements(lines: list[str]) -> list[ResumeBullet]:
    bullets: list[ResumeBullet] = []
    seen: set[str] = set()
    for line in lines:
        bullet = make_bullet(line)
        if not bullet.text or bullet.text in seen:
            continue
        seen.add(bullet.text)
        bullets.append(bullet)
    return bullets


def _parse_experience_header(
    header_lines: list[str],
) -> tuple[str, str, str | None, DateRange | None] | None:
    combined = " ".join(header_lines)
    dates = parse_date_range(combined)
    parts = _parts_from_lines(header_lines)
    if not parts:
        return None

    title_index = next(
        (index for index, part in enumerate(parts) if _looks_like_role(part)),
        0,
    )
    title = _clean_part(parts[title_index])
    remaining = [part for index, part in enumerate(parts) if index != title_index]
    company: str | None = None
    location_parts: list[str] = []
    for part in remaining:
        if URL_RE.search(part):
            continue
        if company is None:
            company = part
        else:
            location_parts.append(part)

    if not title or company is None:
        return None
    location = ", ".join(location_parts) if location_parts else None
    return title, company, location, dates


def _employment_type(text: str) -> EmploymentType:
    if "intern" in text or "internship" in text:
        return EmploymentType.INTERNSHIP
    if "freelance" in text:
        return EmploymentType.FREELANCE
    if "trainee" in text or "training" in text:
        return EmploymentType.TRAINING
    if "contract" in text:
        return EmploymentType.CONTRACT
    if "part-time" in text or "part time" in text:
        return EmploymentType.PART_TIME
    return EmploymentType.FULL_TIME


def _work_mode(text: str, location: str | None) -> WorkMode | None:
    match = WORK_MODE_RE.search(f"{text} {location or ''}")
    if not match:
        return None
    value = match.group(1).casefold().replace("-", "").replace(" ", "")
    if value == "remote":
        return WorkMode.REMOTE
    if value == "hybrid":
        return WorkMode.HYBRID
    if value in {"onsite", "inoffice"}:
        return WorkMode.ONSITE
    return None


def _split_education_blocks(lines: list[str]) -> list[list[str]]:
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if not line.strip():
            if current:
                blocks.append(current)
                current = []
            continue
        if DEGREE_RE.search(line) and current and any(DEGREE_RE.search(item) for item in current):
            blocks.append(current)
            current = [line]
            continue
        current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _parts_from_lines(lines: list[str]) -> list[str]:
    parts: list[str] = []
    for line in lines:
        cleaned = _strip_dates_and_gpa(line)
        cleaned = _HEADER_LABEL_RE.sub("", cleaned)
        cleaned = re.sub(r"\s+at\s+", " | ", cleaned, flags=re.IGNORECASE)
        # Spaced dashes separate fields too ("M.Sc. - University - 2021"; dates are
        # already stripped, and normalization turns em/en dashes into hyphens).
        for chunk in re.split(r"[|·•]|\s[-—–]\s", cleaned):
            for part in chunk.split(","):
                part = _clean_part(part)
                if part:
                    parts.append(part)
    return parts


def _strip_dates_and_gpa(text: str) -> str:
    dates = parse_date_range(text)
    if dates and dates.raw:
        text = text.replace(dates.raw, " ")
    gpa = GPA_RE.search(text)
    if gpa:
        text = text.replace(gpa.group(0), " ")
    return text


def _clean_degree(text: str) -> str:
    degree = re.split(r"\bin\b", text, maxsplit=1, flags=re.IGNORECASE)[0]
    return _clean_part(degree)


def _field_of_study(text: str) -> str | None:
    parts = re.split(r"\bin\b", text, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) < 2:
        return None
    field = _clean_part(parts[1])
    return field or None


def _education_location(
    parts: list[str],
    institution: str,
    degree_text: str | None,
    field_of_study: str | None,
) -> str | None:
    candidates = [
        part
        for part in parts
        if part not in {institution, degree_text, field_of_study}
        and not DEGREE_RE.search(part)
        and not INSTITUTION_RE.search(part)
        and not GPA_RE.match(part)
    ]
    if not candidates:
        return None
    return ", ".join(candidates)


def _project_description(block: Block, name: str) -> str | None:
    text = " ".join(block.header_lines)
    dates = parse_date_range(text)
    if dates and dates.raw:
        text = text.replace(dates.raw, " ")
    text = URL_RE.sub(" ", text)
    text = text.replace(name, " ", 1)
    text = re.sub(r"[,|·•]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    return text or None


def _experience_confidence(
    title: str, company: str, dates: DateRange | None, bullets: list[str]
) -> float:
    score = 0.45
    if company:
        score += 0.15
    if dates:
        score += 0.15
    if bullets:
        score += 0.15
    if _looks_like_role(title):
        score += 0.1
    return min(score, 0.95)


def _education_confidence(
    institution: str, degree_text: str | None, dates: DateRange | None
) -> float:
    score = 0.5
    if INSTITUTION_RE.search(institution):
        score += 0.2
    if degree_text:
        score += 0.2
    if dates:
        score += 0.1
    return min(score, 0.95)


def _project_confidence(name: str, block: Block) -> float:
    score = 0.4
    if name:
        score += 0.15
    if block.bullet_lines:
        score += 0.2
    if extract_links(block.text):
        score += 0.1
    if len(block.header_lines) > 1:
        score += 0.05
    return min(score, 0.95)


def _looks_like_role(text: str) -> bool:
    words = {word.casefold().strip(".,:;()[]") for word in text.split()}
    return bool(words & ROLE_KEYWORDS)


def _is_location(text: str) -> bool:
    return bool(_LOCATION_RE.match(text)) or bool(WORK_MODE_RE.search(text))


def _clean_part(text: str) -> str:
    return text.strip(" \t-–—:;,|·•")


def _preview(text: str, limit: int = 80) -> str:
    single_line = re.sub(r"\s+", " ", text).strip()
    return f"{single_line[:limit]}..." if len(single_line) > limit else single_line
