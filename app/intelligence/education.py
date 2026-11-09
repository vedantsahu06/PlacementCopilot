"""Shared deterministic education-level extraction and ranking."""

import re
from collections.abc import Iterable

EDUCATION_RANKS: dict[str, int] = {
    "associate": 1,
    "bachelor": 2,
    "master": 3,
    "phd": 4,
}

_EDUCATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("phd", re.compile(r"\b(?:ph\.?\s?d\.?|doctorate)\b", re.IGNORECASE)),
    (
        "master",
        re.compile(
            r"\b(?:master(?:'s)?|m\.?\s?tech|m\.?\s?sc\.?|m\.?\s?s\.?|mba)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "bachelor",
        re.compile(
            r"\b(?:bachelor(?:'s)?|b\.?\s?tech|b\.?\s?sc\.?|b\.?\s?e\.?|"
            r"undergraduate degree)\b",
            re.IGNORECASE,
        ),
    ),
    ("associate", re.compile(r"\b(?:associate(?:'s)? degree|diploma)\b", re.IGNORECASE)),
)


def extract_education_level(text: str) -> str | None:
    """Return the highest degree named in one piece of text."""

    for level, pattern in _EDUCATION_PATTERNS:
        if pattern.search(text):
            return level
    return None


def highest_education_level(texts: Iterable[str]) -> str | None:
    """Return the highest degree across several resume education entries."""

    best: str | None = None
    for text in texts:
        level = extract_education_level(text)
        if level is not None and (best is None or education_rank(level) > education_rank(best)):
            best = level
    return best


def education_rank(level: str | None) -> int:
    if level is None:
        return 0
    return EDUCATION_RANKS.get(level.casefold(), 0)
