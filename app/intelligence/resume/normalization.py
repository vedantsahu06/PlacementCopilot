"""Text cleanup and quality heuristics for resume extraction."""

import re
import unicodedata

_BULLET_CHARS = {
    "\u2022",
    "\u25cf",
    "\u25aa",
    "\u25e6",
    "\u2023",
    "\u2219",
    "\u00b7",
    "\u27a2",
    "\u27a4",
    "\u25b8",
    "\u25ba",
    "\u2043",
}
_TRANSLATION = str.maketrans(
    {
        "\u00a0": " ",
        "\u2007": " ",
        "\u202f": " ",
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u2026": "...",
    }
)
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_PAGE_NUMBER_RE = re.compile(r"^(?:page\s+)?\d{1,3}(?:\s+of\s+\d{1,3})?$", re.IGNORECASE)
_SEPARATOR_RE = re.compile(r"^[=_~-]{3,}$")


def normalize_text(raw: str) -> str:
    """Normalize extracted text while preserving section boundaries."""

    text = unicodedata.normalize("NFKC", raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.translate(_TRANSLATION)

    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.replace("\t", "    ").strip()
        if not line:
            lines.append("")
            continue
        if line[0] in _BULLET_CHARS:
            line = "-" + line[1:]
        line = re.sub(r"[ ]{2,}", " ", line)
        if _PAGE_NUMBER_RE.match(line) or _SEPARATOR_RE.match(line):
            lines.append("")
            continue
        lines.append(line)

    cleaned: list[str] = []
    for line in lines:
        if line == "" and (not cleaned or cleaned[-1] == ""):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def normalize_heading(line: str) -> str:
    """Reduce a heading candidate to a comparable phrase."""

    text = line.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9+#./ ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_bullet_line(line: str) -> bool:
    stripped = line.lstrip()
    return bool(stripped) and stripped[0] in {"-", "*", "+", ">"}


def strip_bullet(line: str) -> str:
    stripped = line.lstrip()
    if stripped and stripped[0] in {"-", "*", "+", ">"}:
        return stripped[1:].strip()
    return stripped


def is_low_text_quality(text: str) -> bool:
    """Flag extraction that is too short, symbol-heavy, or visibly corrupted."""

    stripped = text.strip()
    if len(stripped) < 40:
        return True
    visible = [char for char in stripped if not char.isspace()]
    if not visible:
        return True
    alphanumeric = sum(char.isalnum() for char in visible)
    replacements = sum(char == "\ufffd" for char in visible)
    return alphanumeric / len(visible) < 0.55 or replacements / len(visible) > 0.02


def detect_multi_column(text: str) -> bool:
    """Conservative heuristic for side-by-side text extraction.

    A few wide-gap lines are normal in skills sections, so at least three
    long column-like lines must appear before the warning is raised.
    """

    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 8:
        return False
    column_like = 0
    for line in lines[:200]:
        if len(line) < 50:
            continue
        if len(re.findall(r"\S {3,}\S", line)) >= 2:
            column_like += 1
    return column_like >= 3 and column_like / min(len(lines), 200) >= 0.08
