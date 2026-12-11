"""Text extraction for PDF and DOCX resumes."""

import io
from dataclasses import dataclass, field

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from app.intelligence.resume.normalization import detect_multi_column, is_low_text_quality
from app.intelligence.resume.validation import (
    MAX_EXTRACTED_CHARS,
    MAX_PDF_PAGES,
    ResumeValidationError,
    ValidationCode,
)
from app.schemas.common import FileType
from app.schemas.resume import ParseWarning, ResumeUpload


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
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            failed_pages += 1
            pages.append("")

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
    if detect_multi_column(text):
        warnings.append(
            ParseWarning(
                code="MULTI_COLUMN_LAYOUT",
                message="Side-by-side layout detected; section order may be imperfect.",
            )
        )
    return ExtractionResult(text=text, page_count=page_count, warnings=warnings)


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
