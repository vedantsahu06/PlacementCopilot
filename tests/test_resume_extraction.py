from app.intelligence.resume.extraction import extract_text
from app.intelligence.resume.validation import validate_resume_file
from tests.file_factories import make_docx, make_pdf

SAMPLE_TEXT = """ARJUN MEHTA
arjun.mehta@example.com | +91 98765 43210
Bengaluru, India
EXPERIENCE
Backend Engineering Intern, Acme Cloud, May 2025 - Aug 2025
- Built FastAPI services for billing.
- Reduced latency by 35% with Redis caching.
"""


def test_pdf_text_and_page_count_are_extracted() -> None:
    content = make_pdf(SAMPLE_TEXT)
    upload = validate_resume_file("resume.pdf", content)
    result = extract_text(upload, content)
    assert "ARJUN MEHTA" in result.text
    assert "FastAPI" in result.text
    assert result.page_count == 1
    assert result.warnings == []


def test_blank_pdf_is_flagged_as_scanned() -> None:
    content = make_pdf("")
    upload = validate_resume_file("scan.pdf", content)
    result = extract_text(upload, content)
    assert result.text.strip() == ""
    assert [warning.code for warning in result.warnings] == ["SCANNED_PDF"]


def test_symbol_heavy_pdf_is_low_quality() -> None:
    content = make_pdf("@@@@ #### $$$$ %%%% ^^^^ &&&& **** !!!! ~~~~")
    upload = validate_resume_file("noisy.pdf", content)
    result = extract_text(upload, content)
    assert "LOW_TEXT_QUALITY" in {warning.code for warning in result.warnings}


def test_wide_gap_pdf_is_flagged_as_multi_column() -> None:
    lines = [
        "Skills        Python        Java        SQL        Docker",
        "Frameworks    FastAPI       React       Django     Express",
        "Databases     PostgreSQL    MongoDB     Redis      MySQL",
        "Cloud         AWS           Azure       GCP        Vercel",
        "Tools         Git           GitHub      Jira       Postman",
        "Practices     Agile         Scrum       TDD        CI/CD",
        "Projects      Copilot       Attendance  Billing    Chatbot",
        "Education     VIT           IIT         NIT        BITS",
    ]
    content = make_pdf("\n".join(lines))
    upload = validate_resume_file("columns.pdf", content)
    result = extract_text(upload, content)
    assert "MULTI_COLUMN_LAYOUT" in {warning.code for warning in result.warnings}


def test_docx_paragraphs_and_tables_are_extracted() -> None:
    content = make_docx(
        "ARJUN MEHTA\nSKILLS",
        table=[["Python", "FastAPI"], ["Docker", "AWS"]],
    )
    upload = validate_resume_file("resume.docx", content)
    result = extract_text(upload, content)
    assert "ARJUN MEHTA" in result.text
    assert "Python | FastAPI" in result.text
    assert "Docker | AWS" in result.text
    assert result.page_count is None
    assert result.warnings == []


def test_empty_docx_is_low_quality() -> None:
    content = make_docx("")
    upload = validate_resume_file("empty.docx", content)
    result = extract_text(upload, content)
    assert "LOW_TEXT_QUALITY" in {warning.code for warning in result.warnings}
