"""Validate resume uploads before extraction."""

import hashlib
import io
import zipfile
from enum import StrEnum
from pathlib import Path

from app.schemas.common import FileType
from app.schemas.resume import ResumeUpload

MAX_RESUME_BYTES = 10 * 1024 * 1024

_DOCX_MIME_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
}
_PDF_MIME_TYPES = {
    "application/pdf",
    "application/x-pdf",
    "application/octet-stream",
    "binary/octet-stream",
}


class ValidationCode(StrEnum):
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    EMPTY_FILE = "EMPTY_FILE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    CORRUPT_FILE = "CORRUPT_FILE"
    MISMATCHED_FILE_TYPE = "MISMATCHED_FILE_TYPE"
    MISMATCHED_MIME_TYPE = "MISMATCHED_MIME_TYPE"
    ENCRYPTED_PDF = "ENCRYPTED_PDF"


class ResumeValidationError(ValueError):
    def __init__(self, code: ValidationCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_resume_file(
    filename: str,
    content: bytes,
    mime_type: str | None = None,
    max_bytes: int = MAX_RESUME_BYTES,
) -> ResumeUpload:
    safe_name = Path(filename).name
    if not safe_name:
        raise ResumeValidationError(ValidationCode.UNSUPPORTED_FILE_TYPE, "Filename is empty.")

    suffix = Path(safe_name).suffix.casefold()
    if suffix not in {".pdf", ".docx"}:
        raise ResumeValidationError(
            ValidationCode.UNSUPPORTED_FILE_TYPE,
            "Only PDF and DOCX resumes are supported.",
        )
    if not content:
        raise ResumeValidationError(ValidationCode.EMPTY_FILE, "The uploaded file is empty.")
    if len(content) > max_bytes:
        raise ResumeValidationError(
            ValidationCode.FILE_TOO_LARGE,
            f"The file exceeds the {max_bytes // (1024 * 1024)} MB limit.",
        )

    is_pdf = content.lstrip().startswith(b"%PDF-")
    is_docx = _is_docx(content)
    if not is_pdf and not is_docx:
        raise ResumeValidationError(
            ValidationCode.CORRUPT_FILE, "The file is corrupt or unreadable."
        )
    if suffix == ".pdf" and not is_pdf:
        raise ResumeValidationError(
            ValidationCode.MISMATCHED_FILE_TYPE,
            "The filename ends in .pdf but the contents are not a PDF.",
        )
    if suffix == ".docx" and not is_docx:
        raise ResumeValidationError(
            ValidationCode.MISMATCHED_FILE_TYPE,
            "The filename ends in .docx but the contents are not a DOCX document.",
        )

    if mime_type:
        normalized_mime = mime_type.split(";", 1)[0].strip().casefold()
        allowed = _PDF_MIME_TYPES if is_pdf else _DOCX_MIME_TYPES
        if normalized_mime not in allowed:
            raise ResumeValidationError(
                ValidationCode.MISMATCHED_MIME_TYPE,
                f"Unsupported MIME type {mime_type!r} for this file.",
            )

    return ResumeUpload(
        filename=safe_name,
        file_type=FileType.PDF if is_pdf else FileType.DOCX,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


def _is_docx(content: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError):
        return False
    return "word/document.xml" in names and "[Content_Types].xml" in names
