from app.intelligence.jd.extraction import (
    extract_education_level,
    extract_jd,
    extract_jd_requirements,
    extract_min_years,
    html_to_text,
    make_excerpt,
)
from app.intelligence.taxonomy import get_taxonomy


def test_html_to_text_normalizes_unicode_and_skips_attribution() -> None:
    raw = (
        "<p>Embedded Software Engineer \ufffd Flight Management System</p>"
        "<p>Classes for children aged 8\u201316 years.</p>"
        "<p>Originally posted on Himalayas</p>"
    )

    text = html_to_text(raw)

    assert text == (
        "Embedded Software Engineer - Flight Management System\n\n"
        "Classes for children aged 8-16 years."
    )


def test_html_to_text_preserves_paragraph_and_list_structure() -> None:
    raw = "<h2>Requirements</h2><p>Python and FastAPI.</p><ul><li>Docker</li><li>AWS</li></ul>"

    assert html_to_text(raw).splitlines() == [
        "Requirements",
        "",
        "Python and FastAPI.",
        "",
        "Docker",
        "",
        "AWS",
    ]


def test_make_excerpt_stays_short_and_marks_truncation() -> None:
    text = "First sentence. Second sentence. Third sentence."

    excerpt = make_excerpt(text, max_chars=20)

    assert excerpt == "First sentence. ..."
    assert len(excerpt) <= 24


def test_make_excerpt_does_not_cut_a_word() -> None:
    excerpt = make_excerpt("alpha beta gamma delta", max_chars=12)

    assert excerpt
    assert excerpt.endswith("...")
    assert "gam..." not in excerpt


def test_extract_min_years_ignores_unrelated_ranges() -> None:
    assert extract_min_years("Classes for children aged 8-16 years.") is None
    assert extract_min_years("Our company has 25 years of experience in aerospace.") is None
    assert extract_min_years("Experience with Python and Docker.") is None


def test_extract_min_years_reads_stated_ranges_and_variants() -> None:
    assert extract_min_years("2-12+ years of industry experience.") == 2.0
    assert extract_min_years("Requires 5+ years of experience.") == 5.0
    assert extract_min_years("Experience: 3\u20135 years.") == 3.0
    assert extract_min_years("Candidates need 2 years of hands-on experience.") == 2.0
    assert extract_min_years("Four years of experience.") is None


def test_extract_education_level_prefers_the_highest_degree() -> None:
    assert extract_education_level("Bachelor's degree required.") == "bachelor"
    assert extract_education_level("Master's degree or PhD preferred.") == "phd"
    assert extract_education_level("No degree required.") is None


def test_extract_jd_requirements_splits_required_and_preferred_skills() -> None:
    taxonomy = get_taxonomy()
    text = (
        "Required: Python, FastAPI, PostgreSQL, Docker, and AWS.\n\n"
        "Nice to have: Kubernetes, Redis, and CI/CD."
    )

    requirements = extract_jd_requirements(text, taxonomy)

    assert requirements.required_skills == [
        "python",
        "fastapi",
        "postgresql",
        "docker",
        "aws",
    ]
    assert requirements.preferred_skills == ["kubernetes", "redis", "ci_cd"]


def test_extract_jd_requirements_removes_preferred_duplicates() -> None:
    taxonomy = get_taxonomy()
    text = "Required: Python.\n\nPreferred: Python and Docker."

    requirements = extract_jd_requirements(text, taxonomy)

    assert requirements.required_skills == ["python"]
    assert requirements.preferred_skills == ["docker"]


def test_extract_jd_end_to_end() -> None:
    taxonomy = get_taxonomy()
    raw = (
        "<p>We build Python services with PostgreSQL and Docker.</p>"
        "<p>Nice to have: Kubernetes and Redis.</p>"
        "<p>3+ years of experience required. Bachelor's degree preferred.</p>"
    )

    extracted = extract_jd(raw, taxonomy)

    assert "We build Python services" in extracted.text
    assert extracted.excerpt
    assert extracted.requirements.required_skills == ["python", "postgresql", "docker"]
    assert extracted.requirements.preferred_skills == ["kubernetes", "redis"]
    assert extracted.requirements.min_years_experience == 3.0
    assert extracted.requirements.education_level == "bachelor"
