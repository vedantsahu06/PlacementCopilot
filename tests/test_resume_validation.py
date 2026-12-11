import pytest

from app.intelligence.resume.validation import (
    ResumeValidationError,
    ValidationCode,
    validate_resume_file,
)
from app.schemas.common import FileType
from tests.file_factories import make_docx, make_pdf

SAMPLE_TEXT = """ARJUN MEHTA
arjun.mehta@example.com | +91 98765 43210
Bengaluru, India
EXPERIENCE
Backend Engineering Intern, Acme Cloud, May 2025 - Aug 2025
- Built FastAPI services for billing.
"""


def test_valid_pdf_is_accepted() -> None:
    content = make_pdf(SAMPLE_TEXT)
    upload = validate_resume_file("resume.pdf", content, mime_type="application/pdf")
    assert upload.file_type == FileType.PDF
    assert upload.size_bytes == len(content)
    assert len(upload.sha256) == 64


def test_valid_docx_is_accepted_with_octet_stream() -> None:
    upload = validate_resume_file(
        "resume.docx",
        make_docx(SAMPLE_TEXT),
        mime_type="application/octet-stream",
    )
    assert upload.file_type == FileType.DOCX


def test_filename_is_reduced_to_basename() -> None:
    upload = validate_resume_file("../private/resume.pdf", make_pdf(SAMPLE_TEXT))
    assert upload.filename == "resume.pdf"


@pytest.mark.parametrize(
    ("filename", "content", "code"),
    [
        ("resume.txt", b"hello", ValidationCode.UNSUPPORTED_FILE_TYPE),
        ("resume.pdf", b"", ValidationCode.EMPTY_FILE),
        ("resume.pdf", b"not a pdf", ValidationCode.CORRUPT_FILE),
        ("resume.docx", b"PK\x03\x04" + b"\x00" * 64, ValidationCode.CORRUPT_FILE),
    ],
)
def test_invalid_files_raise_typed_errors(
    filename: str, content: bytes, code: ValidationCode
) -> None:
    with pytest.raises(ResumeValidationError) as exc_info:
        validate_resume_file(filename, content)
    assert exc_info.value.code == code


def test_pdf_with_docx_contents_is_rejected_as_mismatch() -> None:
    with pytest.raises(ResumeValidationError) as exc_info:
        validate_resume_file("resume.pdf", make_docx(SAMPLE_TEXT))
    assert exc_info.value.code == ValidationCode.MISMATCHED_FILE_TYPE


def test_wrong_mime_type_is_rejected() -> None:
    with pytest.raises(ResumeValidationError) as exc_info:
        validate_resume_file("resume.pdf", make_pdf(SAMPLE_TEXT), mime_type="text/plain")
    assert exc_info.value.code == ValidationCode.MISMATCHED_MIME_TYPE


def test_size_limit_is_enforced_before_parsing() -> None:
    with pytest.raises(ResumeValidationError) as exc_info:
        validate_resume_file("resume.pdf", b"%PDF-" + b"x" * 100, max_bytes=10)
    assert exc_info.value.code == ValidationCode.FILE_TOO_LARGE


def test_pdf_magic_may_be_preceded_by_whitespace() -> None:
    upload = validate_resume_file("resume.pdf", b"\n" + make_pdf(SAMPLE_TEXT))
    assert upload.file_type == FileType.PDF


def test_docx_zip_bombs_are_rejected() -> None:
    import io
    import zipfile

    from app.intelligence.resume.validation import (
        MAX_DOCX_UNCOMPRESSED_BYTES,
        ResumeValidationError,
        ValidationCode,
        validate_resume_file,
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", b"0" * (MAX_DOCX_UNCOMPRESSED_BYTES + 1))
    content = buffer.getvalue()
    assert len(content) < 1024 * 1024  # small on disk, huge when expanded
    with pytest.raises(ResumeValidationError) as info:
        validate_resume_file("bomb.docx", content)
    assert info.value.code is ValidationCode.FILE_TOO_LARGE


def test_pdfs_over_the_page_limit_are_rejected() -> None:
    import io

    from pypdf import PdfWriter

    from app.intelligence.resume.extraction import extract_text
    from app.intelligence.resume.validation import (
        MAX_PDF_PAGES,
        ResumeValidationError,
        ValidationCode,
        validate_resume_file,
    )

    writer = PdfWriter()
    for _ in range(MAX_PDF_PAGES + 1):
        writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    content = buffer.getvalue()
    upload = validate_resume_file("long.pdf", content)
    with pytest.raises(ResumeValidationError) as info:
        extract_text(upload, content)
    assert info.value.code is ValidationCode.TOO_MANY_PAGES
