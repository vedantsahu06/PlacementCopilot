"""Turn public job-description HTML into compact, structured requirements.

The market corpus stores only a short excerpt and derived facts. This module is
also used for user-submitted descriptions, so it deliberately avoids an LLM and
keeps every transformation reproducible.
"""

import html
import re
import unicodedata
from dataclasses import dataclass

from app.intelligence.education import extract_education_level
from app.intelligence.taxonomy import Taxonomy
from app.schemas.jd import JDRequirements

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BLOCK_TAG_RE = re.compile(
    r"</?(?:p|div|h[1-6]|li|ul|ol|tr|table|section|article|header|footer|br)\b[^>]*>",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"[ \t]+")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_YEARS_BEFORE_RE = re.compile(
    r"(?P<low>\d{1,2})(?:\s*(?:-|\u2013|\u2014|to|through)\s*(?P<high>\d{1,2}))?\+?\s*"
    r"(?:years?|yrs?)(?:['\u2019]s?)?(?:\s+of)?(?:\s+[A-Za-z/&+#.-]+){0,5}\s+"
    r"\bexperience\b",
    re.IGNORECASE,
)
_YEARS_AFTER_RE = re.compile(
    r"\bexperience\b(?:\s+of)?\s*[:\-]?\s*(?P<low>\d{1,2})"
    r"(?:\s*(?:-|\u2013|\u2014|to|through)\s*(?P<high>\d{1,2}))?\+?\s*(?:years?|yrs?)",
    re.IGNORECASE,
)
_PREFERRED_MARKERS = (
    "nice to have",
    "preferred",
    "preferably",
    "bonus",
    "a plus",
    "advantage",
    "desirable",
    "good to have",
)
_EXCERPT_MAX_CHARS = 600


@dataclass(frozen=True, slots=True)
class ExtractedJD:
    text: str
    excerpt: str
    requirements: JDRequirements


def html_to_text(raw: str) -> str:
    """Convert sanitized job HTML to readable lines without losing structure."""

    text = _SCRIPT_STYLE_RE.sub(" ", raw)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\ufffd", "-")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    for dash in ("\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015", "\u2212"):
        text = text.replace(dash, "-")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")

    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = _SPACE_RE.sub(" ", raw_line).strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if line.casefold().startswith("originally posted on himalayas"):
            continue
        lines.append(line)

    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def make_excerpt(text: str, max_chars: int = _EXCERPT_MAX_CHARS) -> str:
    """Return a short verbatim excerpt suitable for a public corpus."""

    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned

    sentences = _SENTENCE_RE.split(cleaned)
    excerpt = ""
    for sentence in sentences:
        candidate = f"{excerpt} {sentence}".strip()
        if len(candidate) > max_chars:
            break
        excerpt = candidate
        if len(excerpt) >= max_chars * 0.6:
            break

    if not excerpt:
        excerpt = cleaned[:max_chars].rsplit(" ", 1)[0]

    excerpt = excerpt.rstrip(" ,;:-")
    if len(excerpt) < len(cleaned):
        excerpt = f"{excerpt} ..."
    return excerpt.strip()


def extract_min_years(text: str) -> float | None:
    """Extract the lowest stated experience requirement.

    Both patterns require the word "experience" next to the years phrase, which
    keeps unrelated ranges such as "children aged 8-16 years" out of the result.
    """

    candidates: list[int] = []
    for sentence in _SENTENCE_RE.split(" ".join(text.split())):
        for pattern in (_YEARS_BEFORE_RE, _YEARS_AFTER_RE):
            for match in pattern.finditer(sentence):
                low = int(match.group("low"))
                high = match.group("high")
                if high is not None and int(high) < low:
                    continue
                if 0 <= low <= 20:
                    candidates.append(low)
    return float(min(candidates)) if candidates else None


def extract_jd_requirements(text: str, taxonomy: Taxonomy) -> JDRequirements:
    """Extract taxonomy skill ids and stated experience/education requirements."""

    required: list[str] = []
    preferred: list[str] = []
    for block in _requirement_blocks(text):
        is_preferred = any(marker in block.casefold() for marker in _PREFERRED_MARKERS)
        ids = taxonomy.skill_ids(block)
        target = preferred if is_preferred else required
        for skill_id in ids:
            if skill_id not in target:
                target.append(skill_id)

    required_set = set(required)
    preferred = [skill_id for skill_id in preferred if skill_id not in required_set]
    return JDRequirements(
        required_skills=required,
        preferred_skills=preferred,
        min_years_experience=extract_min_years(text),
        education_level=extract_education_level(text),
    )


def extract_jd(raw_html: str, taxonomy: Taxonomy) -> ExtractedJD:
    text = html_to_text(raw_html)
    return ExtractedJD(
        text=text,
        excerpt=make_excerpt(text),
        requirements=extract_jd_requirements(text, taxonomy),
    )


def _requirement_blocks(text: str) -> list[str]:
    """Split into paragraphs, or sentences when a posting is one long block."""

    blocks = [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]
    if len(blocks) <= 1:
        blocks = [sentence.strip() for sentence in _SENTENCE_RE.split(text) if sentence.strip()]
    return blocks
