"""Deterministic date-range parsing for resumes.

Resumes mix many formats, so dates are stored as strings rather than ``date``
objects. A parser can still normalize the common cases without guessing.
"""

import re

from app.schemas.resume import DateRange

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_MONTH_TOKEN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)"
)
_TOKEN = rf"(?:{_MONTH_TOKEN}\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}}-\d{{2}}|\d{{4}})"
_SEPARATOR = r"(?:-|\u2013|\u2014|to|until|through)"
_END_TOKEN = rf"(?:{_TOKEN}|present|current|now)"
_RANGE_RE = re.compile(
    rf"(?P<start>{_TOKEN})\s*{_SEPARATOR}\s*(?P<end>{_END_TOKEN})",
    re.IGNORECASE,
)
_SINGLE_RE = re.compile(_TOKEN, re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def parse_date_range(text: str) -> DateRange | None:
    """Return the first usable date range or single date in ``text``."""

    if not text:
        return None

    range_match = _RANGE_RE.search(text)
    if range_match:
        raw = range_match.group(0)
        start = _normalize_token(range_match.group("start"))
        end_raw = range_match.group("end")
        is_current = end_raw.casefold() in {"present", "current", "now"}
        end = None if is_current else _normalize_token(end_raw)
        return DateRange(raw=raw, start=start, end=end, is_current=is_current)

    single = _SINGLE_RE.search(text)
    if single:
        raw = single.group(0)
        return DateRange(raw=raw, start=None, end=_normalize_token(raw), is_current=False)

    return None


def looks_like_date(text: str) -> bool:
    """Whether a line contains date evidence even if parsing later fails."""

    return bool(_YEAR_RE.search(text) or re.search(_MONTH_TOKEN, text, re.IGNORECASE))


def _normalize_token(token: str) -> str:
    token = token.strip()
    month_year = re.fullmatch(rf"({_MONTH_TOKEN})\s+(\d{{4}})", token, re.IGNORECASE)
    if month_year:
        month = _MONTHS[month_year.group(1).casefold()]
        return f"{month_year.group(2)}-{month:02d}"

    numeric = re.fullmatch(r"(\d{1,2})/(\d{4})", token)
    if numeric:
        month = int(numeric.group(1))
        if 1 <= month <= 12:
            return f"{numeric.group(2)}-{month:02d}"

    iso = re.fullmatch(r"(\d{4})-(\d{2})", token)
    if iso and 1 <= int(iso.group(2)) <= 12:
        return token

    year = re.fullmatch(r"\d{4}", token)
    if year:
        return token

    return token
