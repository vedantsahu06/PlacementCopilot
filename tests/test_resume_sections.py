from pathlib import Path

from app.intelligence.resume.normalization import normalize_text
from app.intelligence.resume.sections import (
    REQUIRED_SECTIONS,
    detect_heading,
    detect_sections,
)
from app.schemas.common import ResumeSection

FIXTURES = Path(__file__).parent / "fixtures"


def test_heading_variants_are_recognized() -> None:
    assert detect_heading("WORK EXPERIENCE:") == ResumeSection.EXPERIENCE
    assert detect_heading("Technical Skills") == ResumeSection.SKILLS
    assert detect_heading("Cloud & DevOps") is None
    assert detect_heading("Academic Projects") == ResumeSection.PROJECTS
    assert detect_heading("Awards and Honors") == ResumeSection.ACHIEVEMENTS
    assert detect_heading("Contact Information") == ResumeSection.CONTACT


def test_inline_skill_lists_are_not_headings() -> None:
    assert detect_heading("Skills: Python, Java, SQL") is None
    assert detect_heading("Experience: 3 years") is None
    assert detect_heading("- Built APIs") is None


def test_sections_split_fixture_resume() -> None:
    text = normalize_text((FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8"))
    sections = detect_sections(text)
    assert sections.has_content(ResumeSection.SUMMARY)
    assert sections.has_content(ResumeSection.EDUCATION)
    assert sections.has_content(ResumeSection.EXPERIENCE)
    assert sections.has_content(ResumeSection.PROJECTS)
    assert sections.has_content(ResumeSection.SKILLS)
    assert sections.missing_required() == ()
    assert "Backend-focused" in sections.text(ResumeSection.SUMMARY)


def test_missing_required_sections_are_reported() -> None:
    sections = detect_sections("ARJUN MEHTA\narjun@example.com\nSKILLS\nPython, SQL")
    assert sections.missing_required() == (
        ResumeSection.EDUCATION,
        ResumeSection.EXPERIENCE,
    )
    assert ResumeSection.SKILLS in REQUIRED_SECTIONS


def test_contact_heading_content_is_included_in_contact_lines() -> None:
    sections = detect_sections(
        "ARJUN MEHTA\nCONTACT\narjun@example.com\n+91 98765 43210\nSKILLS\nPython"
    )
    joined = "\n".join(sections.contact_lines())
    assert "ARJUN MEHTA" in joined
    assert "arjun@example.com" in joined
    assert sections.has_content(ResumeSection.SKILLS)


def test_repeated_headings_merge_content() -> None:
    sections = detect_sections(
        "EXPERIENCE\nBackend Intern, Acme, 2024 - 2025\nPROJECTS\nCopilot\n"
        "EXPERIENCE\nFrontend Intern, Beta"
    )
    assert len(sections.lines(ResumeSection.EXPERIENCE)) >= 2
    assert sections.has_content(ResumeSection.PROJECTS)
