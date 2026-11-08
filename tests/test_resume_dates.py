import pytest

from app.intelligence.resume.dates import looks_like_date, parse_date_range


@pytest.mark.parametrize(
    ("text", "start", "end", "current"),
    [
        ("May 2025 - Aug 2025", "2025-05", "2025-08", False),
        ("Jan 2024 \u2013 Present", "2024-01", None, True),
        ("Sept 2024 until Current", "2024-09", None, True),
        ("01/2025 - 08/2025", "2025-01", "2025-08", False),
        ("2025-05 to 2025-08", "2025-05", "2025-08", False),
        ("2022 - 2026", "2022", "2026", False),
        ("Experience: 2023-01 - 2023-12", "2023-01", "2023-12", False),
    ],
)
def test_ranges_are_normalized(text: str, start: str, end: str | None, current: bool) -> None:
    parsed = parse_date_range(text)
    assert parsed is not None
    assert parsed.start == start
    assert parsed.end == end
    assert parsed.is_current is current


@pytest.mark.parametrize(
    ("text", "end"),
    [
        ("2026", "2026"),
        ("Expected May 2026", "2026-05"),
        ("Graduating 12/2025", "2025-12"),
    ],
)
def test_single_dates_are_stored_as_end_dates(text: str, end: str) -> None:
    parsed = parse_date_range(text)
    assert parsed is not None
    assert parsed.start is None
    assert parsed.end == end


def test_text_without_dates_returns_none() -> None:
    assert parse_date_range("Backend Engineering Intern, Acme Cloud") is None
    assert parse_date_range("") is None


def test_date_evidence_detection_is_conservative() -> None:
    assert looks_like_date("May 2025")
    assert looks_like_date("2022 - 2026")
    assert not looks_like_date("Python and FastAPI")
    assert not looks_like_date("CGPA 8.7")
    assert not looks_like_date("20233")
