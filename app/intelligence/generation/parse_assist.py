"""Optional LLM help for resumes the deterministic parser could not read well.

Rules that keep it from inventing data:

* It runs only when the deterministic parse is low-confidence or is missing the name,
  email, experience, or education, and only when it is enabled (PARSER_LLM_FALLBACK).
* It only fills gaps. A value the deterministic parser found is never replaced.
* Every value it proposes must appear in the extracted resume text (compared after
  whitespace and case normalization). Anything not found there is dropped and counted.
* The model output is validated by a Pydantic schema; dates, bullets and skills are not
  taken from the model (the taxonomy and date parser stay authoritative).
* The parse keeps `needs_review=True` and gets an `LLM_ASSISTED` warning naming what
  was filled, so the user confirms it on the Review screen.
"""

import logging
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.intelligence.generation.llm import UNTRUSTED_CONTENT_RULES, StructuredLLM, untrusted
from app.schemas.common import WarningCode
from app.schemas.resume import (
    ContactInfo,
    EducationEntry,
    ExperienceEntry,
    ParseWarning,
    ResumeParse,
)

logger = logging.getLogger(__name__)

LLM_ASSISTED = WarningCode.LLM_ASSISTED.value
_TEXT_LIMIT = 12000


class _Contact(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)


class _Role(BaseModel):
    company: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=160)


class _School(BaseModel):
    institution: str = Field(min_length=1, max_length=200)
    degree: str | None = Field(default=None, max_length=200)


class ResumeExtractionDraft(BaseModel):
    contact: _Contact = Field(default_factory=_Contact)
    experience: list[_Role] = Field(default_factory=list, max_length=20)
    education: list[_School] = Field(default_factory=list, max_length=10)


SYSTEM = (
    "You read resume text and copy out fields exactly as they are written. Copy names, "
    "emails, phone numbers, company names, job titles, institutions and degrees "
    "verbatim from the text. If a field is not present, leave it empty. Never guess, "
    "complete, translate, or reformat a value, and never add an entry that is not in "
    "the text. " + UNTRUSTED_CONTENT_RULES
)


@dataclass(frozen=True)
class AssistOutcome:
    parse: ResumeParse
    filled: list[str]
    dropped: int


def needs_assist(parse: ResumeParse, threshold: float) -> bool:
    codes = {w.code for w in parse.warnings}
    if WarningCode.SCANNED_PDF.value in codes:
        return False  # no text layer: nothing to ground values against
    return (
        parse.confidence < threshold
        or not parse.contact.name
        or not parse.contact.email
        or not parse.experience
        or not parse.education
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


async def assist_parse(llm: StructuredLLM, parse: ResumeParse, text: str) -> AssistOutcome:
    source = _norm(text)
    digits_source = re.sub(r"\D", "", text)

    def grounded(value: str | None) -> bool:
        return bool(value and _norm(value) and _norm(value) in source)

    draft = await llm.generate(
        ResumeExtractionDraft,
        SYSTEM,
        "Copy the contact details, roles (company and title) and education "
        "(institution and degree) from this resume.\n"
        + untrusted("resume", text, limit=_TEXT_LIMIT),
    )

    filled: list[str] = []
    dropped = 0
    contact = parse.contact
    updates: dict[str, str] = {}
    for field_name in ("name", "email"):
        value = getattr(draft.contact, field_name)
        if getattr(contact, field_name) or not value:
            continue
        if grounded(value):
            updates[field_name] = value.strip()
            filled.append(field_name)
        else:
            dropped += 1
    phone = draft.contact.phone
    if not contact.phone and phone:
        phone_digits = re.sub(r"\D", "", phone)
        if 10 <= len(phone_digits) <= 15 and phone_digits in digits_source:
            updates["phone"] = phone.strip()
            filled.append("phone")
        else:
            dropped += 1
    new_contact: ContactInfo = contact.model_copy(update=updates) if updates else contact

    experience = list(parse.experience)
    # Companies the parser already found are left alone: the model only adds roles
    # the parser missed entirely, never a second copy of one it read differently.
    known_companies = {_norm(e.company) for e in experience}
    for role in draft.experience:
        key = _norm(role.company)
        if key in known_companies:
            continue
        if grounded(role.company) and grounded(role.title):
            experience.append(
                ExperienceEntry(company=role.company.strip(), title=role.title.strip(),
                                confidence=0.5)
            )  # fmt: skip
            known_companies.add(key)
            filled.append("experience")
        else:
            dropped += 1

    education = list(parse.education)
    known_schools = {_norm(e.institution) for e in education}
    for school in draft.education:
        if _norm(school.institution) in known_schools:
            continue
        if grounded(school.institution):
            degree = school.degree.strip() if grounded(school.degree) and school.degree else None
            education.append(
                EducationEntry(institution=school.institution.strip(), degree=degree,
                               confidence=0.5)
            )  # fmt: skip
            known_schools.add(_norm(school.institution))
            filled.append("education")
        else:
            dropped += 1

    if dropped:
        logger.info("parse_assist.dropped_ungrounded count=%s", dropped)
    if not filled:
        return AssistOutcome(parse=parse, filled=[], dropped=dropped)

    fields = sorted(set(filled))
    warnings = [
        *parse.warnings,
        ParseWarning(
            code=LLM_ASSISTED,
            message="AI filled in: " + ", ".join(fields) + ". Check these on the Review screen.",
        ),
    ]
    assisted = parse.model_copy(
        update={
            "contact": new_contact,
            "experience": experience,
            "education": education,
            "warnings": warnings,
            "needs_review": True,
        }
    )
    return AssistOutcome(parse=assisted, filled=fields, dropped=dropped)
