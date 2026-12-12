"""Text extraction for PDF and DOCX resumes."""

import io
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from app.intelligence.resume.dates import looks_like_date
from app.intelligence.resume.normalization import detect_multi_column, is_low_text_quality
from app.intelligence.resume.validation import (
    MAX_EXTRACTED_CHARS,
    MAX_PDF_PAGES,
    ResumeValidationError,
    ValidationCode,
)
from app.schemas.common import FileType
from app.schemas.resume import ParseWarning, ResumeUpload

logger = logging.getLogger(__name__)


@dataclass
class ExtractionResult:
    text: str
    page_count: int | None = None
    warnings: list[ParseWarning] = field(default_factory=list)


def extract_text(upload: ResumeUpload, content: bytes) -> ExtractionResult:
    if upload.file_type == FileType.PDF:
        result = _extract_pdf(content)
    else:
        result = _extract_docx(content)
    if len(result.text) > MAX_EXTRACTED_CHARS:
        result.text = result.text[:MAX_EXTRACTED_CHARS]
        result.warnings.append(
            ParseWarning(
                code="TEXT_TRUNCATED",
                message="The resume is unusually long; only the first part was analyzed.",
            )
        )
    return result


def _extract_pdf(content: bytes) -> ExtractionResult:
    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
    except Exception as exc:
        raise ResumeValidationError(
            ValidationCode.CORRUPT_FILE, "The PDF could not be opened."
        ) from exc

    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as exc:
            raise ResumeValidationError(
                ValidationCode.ENCRYPTED_PDF, "The PDF is password-protected."
            ) from exc
        if not unlocked:
            raise ResumeValidationError(
                ValidationCode.ENCRYPTED_PDF, "The PDF is password-protected."
            )

    if len(reader.pages) > MAX_PDF_PAGES:
        raise ResumeValidationError(
            ValidationCode.TOO_MANY_PAGES,
            f"Resumes are limited to {MAX_PDF_PAGES} pages.",
        )

    pages: list[str] = []
    failed_pages = 0
    reordered_pages = 0
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            failed_pages += 1
            pages.append("")
            continue
        columns = _two_column_text(page)
        if columns is not None:
            reordered_pages += 1
            text = columns
        pages.append(text)

    text = "\n\n".join(pages)
    warnings: list[ParseWarning] = []
    page_count = len(pages)
    has_text = sum(len(page.strip()) for page in pages) >= 40
    if pages and not has_text:
        warnings.append(
            ParseWarning(
                code="SCANNED_PDF",
                message="No usable text layer was found. The PDF may be scanned.",
            )
        )
    elif is_low_text_quality(text) or failed_pages:
        warnings.append(
            ParseWarning(
                code="LOW_TEXT_QUALITY",
                message="Extracted text is short or noisy; manual review is recommended.",
            )
        )
    if reordered_pages:
        warnings.append(
            ParseWarning(
                code="MULTI_COLUMN_LAYOUT",
                message="Two-column layout detected and read column by column; check the "
                "sections were assigned correctly.",
            )
        )
    elif detect_multi_column(text):
        warnings.append(
            ParseWarning(
                code="MULTI_COLUMN_LAYOUT",
                message="Side-by-side layout detected; section order may be imperfect.",
            )
        )
    return ExtractionResult(text=text, page_count=page_count, warnings=warnings)


# A gutter is at least this many spaces wide in pypdf's layout rendering.
_GUTTER = "   "
_MIN_COLUMN_ROWS = 4
# A right-side fragment this short that reads as a date is a right-aligned date.
_MAX_DATE_CELL = 32


def _two_column_text(page: Any) -> str | None:
    """Read a two-column page column by column, or return None if it isn't one.

    Plain extraction interleaves side-by-side columns line by line, which scrambles
    sections. pypdf's layout mode keeps horizontal positions as runs of spaces, so a
    second column shows up as text that starts at the same character column on many
    lines, after a wide gap, with text to its left too. Right-aligned dates also line
    up like that, so a candidate column made mostly of dates is ignored.
    """

    try:
        layout = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # layout mode is best effort; plain text is still available
        logger.debug("resume.layout_extraction_failed", exc_info=True)
        return None
    lines = [line.rstrip() for line in layout.splitlines()]
    starts: Counter[int] = Counter()
    for line in lines:
        for match in re.finditer(r"\S {3,}(?=\S)", line):
            starts[match.end()] += 1
    for column, count in starts.most_common(3):
        if count < _MIN_COLUMN_ROWS:
            break
        split = _split_at(lines, column)
        if split is not None:
            return split
    return None


def _split_at(lines: list[str], column: int) -> str | None:
    left: list[str] = []
    right: list[str] = []
    both = 0
    crossing = 0
    right_dates = 0
    for line in lines:
        head, tail = line[:column], line[column:]
        if tail.strip() and head.strip() and not head.endswith(_GUTTER):
            crossing += 1  # text runs through the gutter: not a column boundary
        if head.strip():
            left.append(head.strip())
        if tail.strip():
            right.append(tail.strip())
            if head.strip():
                both += 1
            if len(tail.strip()) <= _MAX_DATE_CELL and looks_like_date(tail.strip()):
                right_dates += 1
    if both < _MIN_COLUMN_ROWS or len(right) < _MIN_COLUMN_ROWS:
        return None
    if crossing > max(1, len(right) // 10):
        return None
    if right_dates * 2 >= len(right):
        return None  # right-aligned dates, not a second column
    return "\n".join(left) + "\n\n" + "\n".join(right)


def _extract_docx(content: bytes) -> ExtractionResult:
    try:
        document = Document(io.BytesIO(content))
    except Exception as exc:
        raise ResumeValidationError(
            ValidationCode.CORRUPT_FILE, "The DOCX document could not be opened."
        ) from exc

    body_parts: list[str] = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, document)
            if paragraph.text.strip():
                body_parts.append(paragraph.text)
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    body_parts.append(" | ".join(cells))

    header_parts: list[str] = []
    footer_parts: list[str] = []
    for section in document.sections:
        header_parts.extend(p.text for p in section.header.paragraphs if p.text.strip())
        footer_parts.extend(p.text for p in section.footer.paragraphs if p.text.strip())

    parts = _dedupe_adjacent([*header_parts, *body_parts, *footer_parts])
    text = "\n".join(parts)
    warnings: list[ParseWarning] = []
    if is_low_text_quality(text):
        warnings.append(
            ParseWarning(
                code="LOW_TEXT_QUALITY",
                message="Extracted text is short or noisy; manual review is recommended.",
            )
        )
    return ExtractionResult(text=text, page_count=None, warnings=warnings)


def _dedupe_adjacent(parts: list[str]) -> list[str]:
    result: list[str] = []
    for part in parts:
        if not result or result[-1] != part:
            result.append(part)
    return result
