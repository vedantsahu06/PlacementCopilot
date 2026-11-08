from app.intelligence.resume.blocks import make_bullet, merge_wrapped_lines, split_blocks
from app.intelligence.resume.normalization import (
    detect_multi_column,
    is_bullet_line,
    is_low_text_quality,
    normalize_heading,
    normalize_text,
    strip_bullet,
)


def test_text_normalization_cleans_unicode_and_layout_noise() -> None:
    raw = (
        "  ARJUN  MEHTA\r\n\r\nEmail:\u00a0a@b.com\r\n"
        "\u2022 Built APIs\r\n1\r\n---\r\n2022 \u2013 2026\r\n"
    )
    assert normalize_text(raw) == ("ARJUN MEHTA\n\nEmail: a@b.com\n- Built APIs\n\n2022 - 2026")


def test_heading_normalization_handles_case_colons_and_ampersands() -> None:
    assert normalize_heading("WORK EXPERIENCE:") == "work experience"
    assert normalize_heading("Cloud & DevOps") == "cloud and devops"
    assert normalize_heading("  Technical Skills  ") == "technical skills"


def test_bullet_detection_and_stripping() -> None:
    normalized = normalize_text("• Built APIs\n* Ran tests\n+ Deployed\n> Fixed bug")
    lines = normalized.splitlines()
    assert all(is_bullet_line(line) for line in lines)
    assert [strip_bullet(line) for line in lines] == [
        "Built APIs",
        "Ran tests",
        "Deployed",
        "Fixed bug",
    ]


def test_low_quality_detection() -> None:
    assert is_low_text_quality("short")
    assert not is_low_text_quality(
        "Python FastAPI PostgreSQL Docker AWS Kubernetes React TypeScript " * 2
    )
    assert is_low_text_quality("\ufffd" * 60)


def test_multi_column_detection_needs_repeated_wide_gaps() -> None:
    columns = [
        "Skills        Python        Java        SQL        Docker        Kubernetes",
        "Frameworks    FastAPI       React       Django     Express       NestJS",
        "Databases     PostgreSQL    MongoDB     Redis      MySQL         SQLite",
        "Cloud         AWS           Azure       GCP        Vercel        Heroku",
        "Tools         Git           GitHub      Jira       Postman       Swagger",
        "Practices     Agile         Scrum       TDD        CI/CD         DevOps",
        "Projects      Copilot       Attendance  Billing    Chatbot       Search",
        "Education     VIT           IIT         NIT        BITS          IIIT",
    ]
    assert detect_multi_column("\n".join(columns))
    assert not detect_multi_column("Python, FastAPI, PostgreSQL, Docker, AWS, React")


def test_wrapped_bullet_lines_are_rejoined() -> None:
    lines = [
        "- Built APIs for billing",
        "and reporting.",
        "EXPERIENCE",
        "- Deployed the service to AWS",
    ]
    assert merge_wrapped_lines(lines) == [
        "- Built APIs for billing and reporting.",
        "EXPERIENCE",
        "- Deployed the service to AWS",
    ]


def test_blocks_split_on_blank_lines_and_after_bullets() -> None:
    blocks = split_blocks(
        [
            "Backend Intern, Acme, 2025 - 2025",
            "- Built APIs",
            "- Wrote tests",
            "Frontend Intern, Beta, 2024 - 2024",
            "- Built screens",
        ]
    )
    assert len(blocks) == 2
    assert blocks[0].header_lines == ["Backend Intern, Acme, 2025 - 2025"]
    assert blocks[0].bullet_lines == ["Built APIs", "Wrote tests"]
    assert blocks[1].header_lines == ["Frontend Intern, Beta, 2024 - 2024"]
    assert blocks[1].bullet_lines == ["Built screens"]


def test_bullet_metadata_is_deterministic() -> None:
    built = make_bullet("Built 12 APIs for billing.")
    assert built.has_action_verb is True
    assert built.has_metric is True
    assert built.word_count == 5

    vague = make_bullet("Responsible for platform work.")
    assert vague.has_action_verb is False
    assert vague.has_metric is False
