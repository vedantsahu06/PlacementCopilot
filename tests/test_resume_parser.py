from pathlib import Path

import pytest

from app.intelligence.resume.contact import extract_contact
from app.intelligence.resume.parser import parse_resume
from app.schemas.common import EmploymentType, WorkMode
from tests.file_factories import make_docx, make_pdf

FIXTURES = Path(__file__).parent / "fixtures"
RESUME_TEXT = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("suffix", ["pdf", "docx"])
def test_full_pipeline_on_backend_fixture(suffix: str) -> None:
    content = make_pdf(RESUME_TEXT) if suffix == "pdf" else make_docx(RESUME_TEXT)
    parsed = parse_resume(f"arjun_mehta_resume.{suffix}", content)

    assert parsed.contact.name == "Arjun Mehta"
    assert parsed.contact.email == "arjun.mehta@example.com"
    assert parsed.contact.phone == "+91 98765 43210"
    assert parsed.contact.location == "Bengaluru, India"
    assert len(parsed.contact.links) == 2
    assert parsed.summary is not None
    assert parsed.summary.startswith("Backend-focused")

    assert len(parsed.education) == 1
    education = parsed.education[0]
    assert education.institution == "Vellore Institute of Technology"
    assert education.degree == "B.Tech"
    assert education.field_of_study == "Computer Science"
    assert education.gpa == "8.7/10"
    assert education.dates.start == "2022"
    assert education.dates.end == "2026"

    assert len(parsed.experience) == 2
    internship, freelance = parsed.experience
    assert internship.title == "Backend Engineering Intern"
    assert internship.company == "Acme Cloud"
    assert internship.employment_type == EmploymentType.INTERNSHIP
    assert internship.work_mode == WorkMode.REMOTE
    assert internship.dates.start == "2025-05"
    assert internship.dates.end == "2025-08"
    assert len(internship.bullets) == 3
    assert internship.bullets[0].has_action_verb is True
    assert internship.bullets[0].has_metric is True
    assert freelance.employment_type == EmploymentType.FREELANCE
    assert freelance.company == "Self-employed"

    assert [project.name for project in parsed.projects] == [
        "Placement Copilot",
        "Smart Attendance System",
    ]
    assert parsed.projects[0].links[0].url == "https://github.com/arjunmehta/placement-copilot"
    assert len(parsed.projects[0].bullets) == 2

    skill_ids = {skill.skill_id for skill in parsed.skills}
    assert {
        "python",
        "fastapi",
        "postgresql",
        "docker",
        "aws",
        "react",
        "nodejs",
        "kubernetes",
        "github_actions",
        "ci_cd",
        "pytest",
        "langgraph",
        "chromadb",
        "opencv",
        "pytorch",
    } <= skill_ids
    assert parsed.warnings == []
    assert parsed.confidence >= 0.85
    assert parsed.needs_review is False
    assert len(parsed.text_hash or "") == 64
    assert parsed.page_count == (1 if suffix == "pdf" else None)


def test_contact_extraction_prefers_name_not_location() -> None:
    contact = extract_contact(
        [
            "Bengaluru, India",
            "ARJUN MEHTA",
            "arjun.mehta@example.com | +91 98765 43210",
            "github.com/arjunmehta | linkedin.com/in/arjunmehta",
        ]
    )
    assert contact.name == "Arjun Mehta"
    assert contact.location == "Bengaluru, India"
    assert {link.label for link in contact.links} == {"GitHub", "LinkedIn"}


def test_docx_table_skills_are_parsed() -> None:
    content = make_docx(
        "ARJUN MEHTA\narjun@example.com\nSKILLS",
        table=[["Languages", "Python", "SQL"], ["Frameworks", "FastAPI", "React"]],
    )
    parsed = parse_resume("resume.docx", content)
    skill_ids = {skill.skill_id for skill in parsed.skills}
    assert {"python", "sql", "fastapi", "react"} <= skill_ids


def test_unknown_skills_emit_a_warning() -> None:
    content = make_docx(
        "ARJUN MEHTA\narjun@example.com\nSKILLS\nLanguages: Python, Fortran, COBOL, Haskell\n"
    )
    parsed = parse_resume("resume.docx", content)
    assert "UNKNOWN_SKILLS" in {warning.code for warning in parsed.warnings}


def test_scanned_pdf_requires_review() -> None:
    parsed = parse_resume("scan.pdf", make_pdf(""))
    codes = {warning.code for warning in parsed.warnings}
    assert "SCANNED_PDF" in codes
    assert parsed.confidence == 0.0
    assert parsed.needs_review is True
    assert parsed.contact.name is None


def test_missing_sections_are_reported_and_require_review() -> None:
    content = make_docx("ARJUN MEHTA\narjun@example.com\nSKILLS\nPython, SQL, Docker\n")
    parsed = parse_resume("resume.docx", content)
    codes = {warning.code for warning in parsed.warnings}
    assert "MISSING_SECTION:education" in codes
    assert "MISSING_SECTION:experience" in codes
    assert parsed.needs_review is True


def test_no_bullets_emits_warning_and_requires_review() -> None:
    content = make_docx(
        "ARJUN MEHTA\narjun@example.com\n"
        "EXPERIENCE\nBackend Intern, Acme Cloud, May 2025 - Aug 2025\n"
        "EDUCATION\nB.Tech in Computer Science, VIT, 2022 - 2026\n"
        "SKILLS\nPython, SQL, Docker\n"
    )
    parsed = parse_resume("resume.docx", content)
    assert [entry.title for entry in parsed.experience] == ["Backend Intern"]
    assert parsed.experience[0].bullets == []
    assert "NO_BULLETS" in {warning.code for warning in parsed.warnings}
    assert parsed.needs_review is True


def test_unparsed_experience_entry_is_reported() -> None:
    content = make_docx(
        "ARJUN MEHTA\narjun@example.com\n"
        "EXPERIENCE\nAcme Cloud\n"
        "EDUCATION\nB.Tech in Computer Science, VIT, 2022 - 2026\n"
        "SKILLS\nPython, SQL, Docker\n"
    )
    parsed = parse_resume("resume.docx", content)
    assert parsed.experience == []
    assert "UNPARSED_ENTRY" in {warning.code for warning in parsed.warnings}
    assert parsed.needs_review is True


def test_multiple_education_entries_are_split() -> None:
    content = make_docx(
        "ARJUN MEHTA\narjun@example.com\n"
        "EDUCATION\n"
        "B.Tech in Computer Science, VIT, 2022 - 2026\n"
        "CGPA: 8.7/10\n"
        "M.Tech in Artificial Intelligence, IIT Bombay, 2026 - 2028\n"
        "EXPERIENCE\nBackend Intern, Acme Cloud, May 2025 - Aug 2025\n"
        "- Built APIs.\n"
        "SKILLS\nPython, SQL, Docker\n"
    )
    parsed = parse_resume("resume.docx", content)
    assert len(parsed.education) == 2
    assert parsed.education[1].degree == "M.Tech"
    assert parsed.education[1].field_of_study == "Artificial Intelligence"
    assert parsed.education[1].institution == "IIT Bombay"
