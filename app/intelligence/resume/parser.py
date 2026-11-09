"""Resume parser orchestrator."""

import hashlib
from dataclasses import dataclass

from app.intelligence.resume.contact import extract_contact
from app.intelligence.resume.entities import (
    parse_achievements,
    parse_certifications,
    parse_education,
    parse_experience,
    parse_projects,
)
from app.intelligence.resume.extraction import extract_text
from app.intelligence.resume.normalization import normalize_text
from app.intelligence.resume.sections import DetectedSections, detect_sections
from app.intelligence.resume.skills import collect_skills
from app.intelligence.resume.validation import MAX_RESUME_BYTES, validate_resume_file
from app.intelligence.taxonomy import get_taxonomy
from app.schemas.common import ResumeSection, WarningCode, missing_section_code
from app.schemas.resume import ParseWarning, ResumeParse, ResumeUpload

PARSER_VERSION = "1.0.0"
_REVIEW_THRESHOLD = 0.7
_SEVERE_WARNINGS = {
    WarningCode.SCANNED_PDF.value,
    WarningCode.LOW_TEXT_QUALITY.value,
    WarningCode.MULTI_COLUMN_LAYOUT.value,
}


@dataclass(frozen=True, slots=True)
class ResumeParseResult:
    upload: ResumeUpload
    text: str
    parse: ResumeParse


def parse_resume_with_text(
    filename: str,
    content: bytes,
    mime_type: str | None = None,
    max_bytes: int = MAX_RESUME_BYTES,
) -> ResumeParseResult:
    """Parse an upload and keep the extracted text for storage/future re-parses."""

    upload = validate_resume_file(filename, content, mime_type=mime_type, max_bytes=max_bytes)
    extraction = extract_text(upload, content)
    parse = parse_extracted_text(
        extraction.text,
        upload,
        page_count=extraction.page_count,
        extraction_warnings=extraction.warnings,
    )
    return ResumeParseResult(upload=upload, text=extraction.text, parse=parse)


def parse_resume(
    filename: str,
    content: bytes,
    mime_type: str | None = None,
    max_bytes: int = MAX_RESUME_BYTES,
) -> ResumeParse:
    return parse_resume_with_text(
        filename,
        content,
        mime_type=mime_type,
        max_bytes=max_bytes,
    ).parse


def parse_extracted_text(
    text: str,
    upload: ResumeUpload,
    *,
    page_count: int | None = None,
    extraction_warnings: list[ParseWarning] | None = None,
) -> ResumeParse:
    taxonomy = get_taxonomy()
    normalized = normalize_text(text)
    sections = detect_sections(normalized)

    contact = extract_contact(sections.contact_lines())
    experience, experience_warnings = parse_experience(
        sections.lines(ResumeSection.EXPERIENCE), taxonomy
    )
    education, education_warnings = parse_education(sections.lines(ResumeSection.EDUCATION))
    projects, project_warnings = parse_projects(sections.lines(ResumeSection.PROJECTS), taxonomy)
    certifications = parse_certifications(sections.lines(ResumeSection.CERTIFICATIONS))
    achievements = parse_achievements(sections.lines(ResumeSection.ACHIEVEMENTS))
    skills, skill_warnings = collect_skills(sections, taxonomy)

    warnings = list(extraction_warnings or [])
    warnings.extend([*experience_warnings, *education_warnings, *project_warnings])
    warnings.extend(skill_warnings)
    warnings.extend(_section_warnings(sections, contact.has_identity))
    if (experience or projects) and not any(
        [entry.bullets for entry in experience] + [project.bullets for project in projects]
    ):
        warnings.append(
            ParseWarning(
                code=WarningCode.NO_BULLETS.value,
                message="Experience or project entries have no bullet points.",
            )
        )
    warnings = _dedupe_warnings(warnings)

    confidence = _confidence(
        contact=contact,
        sections=sections,
        experience=experience,
        education=education,
        projects=projects,
        skills=skills,
        warnings=warnings,
    )
    needs_review = _needs_review(confidence, warnings, experience, education, contact)

    return ResumeParse(
        filename=upload.filename,
        file_type=upload.file_type,
        text_hash=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        page_count=page_count,
        contact=contact,
        summary=sections.text(ResumeSection.SUMMARY) or None,
        education=education,
        experience=experience,
        projects=projects,
        certifications=certifications,
        achievements=achievements,
        skills=skills,
        warnings=warnings,
        confidence=confidence,
        needs_review=needs_review,
        parser_version=PARSER_VERSION,
    )


def _section_warnings(sections: DetectedSections, has_contact_identity: bool) -> list[ParseWarning]:
    warnings = [
        ParseWarning(
            code=missing_section_code(section),
            message=f"No {section.value} section was detected.",
        )
        for section in sections.missing_required()
    ]
    if not has_contact_identity:
        warnings.append(
            ParseWarning(
                code=missing_section_code(ResumeSection.CONTACT),
                message="No usable name, email, or phone was detected.",
            )
        )
    return warnings


def _dedupe_warnings(warnings: list[ParseWarning]) -> list[ParseWarning]:
    result: list[ParseWarning] = []
    seen: set[tuple[str, str]] = set()
    for warning in warnings:
        key = (warning.code, warning.message or "")
        if key in seen:
            continue
        seen.add(key)
        result.append(warning)
    return sorted(result, key=lambda item: (item.code, item.message or ""))


def _confidence(
    *,
    contact,
    sections: DetectedSections,
    experience: list,
    education: list,
    projects: list,
    skills: list,
    warnings: list[ParseWarning],
) -> float:
    score = 0.2
    if contact.name:
        score += 0.05
    if contact.email:
        score += 0.05
    if contact.phone:
        score += 0.03
    if contact.links:
        score += 0.02
    score += 0.05 * sum(
        sections.has_content(section)
        for section in (ResumeSection.EDUCATION, ResumeSection.EXPERIENCE, ResumeSection.SKILLS)
    )
    if experience:
        score += 0.15 + min(0.05, 0.02 * len(experience))
    if education:
        score += 0.1
    if projects:
        score += 0.05
    if len(skills) >= 3:
        score += 0.1
    codes = {warning.code for warning in warnings}
    if not codes & _SEVERE_WARNINGS:
        score += 0.05
    if WarningCode.SCANNED_PDF.value in codes:
        score -= 0.2
    if WarningCode.LOW_TEXT_QUALITY.value in codes:
        score -= 0.1
    return round(max(0.0, min(score, 0.95)), 2)


def _needs_review(confidence: float, warnings, experience, education, contact) -> bool:
    codes = {warning.code for warning in warnings}
    if confidence < _REVIEW_THRESHOLD:
        return True
    if codes & {
        *_SEVERE_WARNINGS,
        WarningCode.UNPARSED_ENTRY.value,
        WarningCode.UNPARSED_DATE_RANGE.value,
        WarningCode.NO_BULLETS.value,
    }:
        return True
    if not experience or not education or not contact.email:
        return True
    return False
