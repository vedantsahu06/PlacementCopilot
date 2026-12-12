"""Contact extraction from the resume header."""

import re

from app.intelligence.resume.constants import ROLE_KEYWORDS
from app.intelligence.resume.links import URL_RE, extract_links
from app.schemas.resume import ContactInfo

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_LOCATION_RE = re.compile(r"^[A-Z][A-Za-z .'-]+,\s*[A-Z][A-Za-z .'-]+$")
_LOCATION_HINTS = {
    "india",
    "usa",
    "united states",
    "uk",
    "united kingdom",
    "canada",
    "germany",
    "singapore",
    "australia",
    "uae",
    "netherlands",
    "ireland",
    "remote",
}


def extract_contact(lines: list[str]) -> ContactInfo:
    header = [line.strip() for line in lines if line.strip()]
    email = _first_email(header)
    phone = _first_phone(header)
    links = extract_links("\n".join(header))
    name = _name(header, email, phone)
    location = _location(header)
    return ContactInfo(name=name, email=email, phone=phone, location=location, links=links)


def _first_email(lines: list[str]) -> str | None:
    for line in lines:
        match = EMAIL_RE.search(line)
        if match:
            return match.group(0).rstrip(".,;")
    return None


def _first_phone(lines: list[str]) -> str | None:
    for line in lines:
        for match in PHONE_RE.finditer(line):
            candidate = match.group(0).strip(" .-()")
            digits = re.sub(r"\D", "", candidate)
            if 10 <= len(digits) <= 15:
                return candidate
    return None


def _name(lines: list[str], email: str | None, phone: str | None) -> str | None:
    for line in _name_candidates(lines[:10]):
        if email and email in line:
            continue
        if phone and phone in line:
            continue
        if URL_RE.search(line) or EMAIL_RE.search(line):
            continue
        if len(line) > 60:
            continue
        if _LOCATION_RE.match(line) or line.casefold() in {
            "remote",
            "hybrid",
            "on-site",
            "onsite",
            "in-office",
        }:
            continue
        words = line.split()
        if not 1 <= len(words) <= 6:
            continue
        if any(char.isdigit() for char in line):
            continue
        lower_words = {word.casefold().strip(".,") for word in words}
        if lower_words & ROLE_KEYWORDS:
            continue
        if lower_words & {"resume", "curriculum", "vitae", "cv"}:
            continue
        cleaned = re.sub(r"^(?:name)\s*[:\-]\s*", "", line, flags=re.IGNORECASE).strip()
        if not cleaned:
            continue
        if cleaned.isupper():
            return cleaned.title()
        return cleaned
    return None


def _name_candidates(lines: list[str]) -> list[str]:
    """Whole lines, but for "Name | email | phone" header lines, the first segment."""

    candidates: list[str] = []
    for line in lines:
        segments = [part.strip() for part in re.split(r"\s[|·•]\s|[|·•]", line)]
        segments = [part for part in segments if part]
        if len(segments) > 1:
            candidates.append(segments[0])
        else:
            candidates.append(line)
    return candidates


def _location(lines: list[str]) -> str | None:
    for line in lines:
        for part in re.split(r"[|·•]", line):
            candidate = part.strip(" ,-")
            if not candidate or EMAIL_RE.search(candidate) or URL_RE.search(candidate):
                continue
            if any(char.isdigit() for char in candidate):
                continue
            if candidate.casefold() in {"remote", "hybrid", "on-site", "onsite", "in-office"}:
                return candidate
            if _LOCATION_RE.match(candidate):
                words = {word.casefold().strip(".,") for word in candidate.split()}
                if not words & ROLE_KEYWORDS:
                    return candidate
            lowered = candidate.casefold()
            if any(hint in lowered for hint in _LOCATION_HINTS):
                if len(candidate.split()) <= 5 and not (
                    {word.casefold() for word in candidate.split()} & ROLE_KEYWORDS
                ):
                    return candidate
    return None
