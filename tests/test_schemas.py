import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas import (
    ROLE_FAMILIES,
    ATSReport,
    ATSWeights,
    CorpusManifest,
    EmploymentType,
    FileType,
    JobDescription,
    ParseWarning,
    ResumeParse,
    ResumeUpload,
    RoleFamily,
    Seniority,
    SkillMention,
    missing_section_code,
)

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_role_families_are_exactly_twelve() -> None:
    assert len(ROLE_FAMILIES) == 12
    assert len(set(ROLE_FAMILIES)) == 12
    assert {family.value for family in ROLE_FAMILIES} == {
        "backend",
        "frontend",
        "fullstack",
        "mobile",
        "data_engineering",
        "data_science",
        "ai_ml",
        "devops_cloud",
        "cybersecurity",
        "qa_automation",
        "embedded_iot",
        "it_network",
    }


def test_ats_weights_match_the_agreed_values_and_total_one_hundred() -> None:
    weights = ATSWeights()
    assert weights.as_dict() == {
        "parsing": 20,
        "section_structure": 15,
        "contact_info": 5,
        "keyword_coverage": 30,
        "keyword_relevance": 10,
        "formatting_length": 10,
        "bullet_quality": 10,
    }
    assert sum(weights.as_dict().values()) == 100

    with pytest.raises(ValidationError, match="exactly 100"):
        ATSWeights(parsing=21)
    with pytest.raises(ValidationError, match="exactly 100"):
        ATSWeights(keyword_coverage=29)


def test_resume_fixture_round_trips() -> None:
    parse = ResumeParse.model_validate(load_fixture("resume_parse_backend.json"))
    assert parse.contact.has_identity
    assert parse.contact.email == "arjun.mehta@example.com"
    assert parse.experience[0].employment_type == EmploymentType.INTERNSHIP
    assert parse.experience[0].skills == ["python", "fastapi", "redis", "postgresql"]
    assert parse.file_type == FileType.PDF
    assert parse.warnings[0].code == missing_section_code("certifications")
    assert parse.needs_review is False

    dumped = parse.model_dump(mode="json")
    assert ResumeParse.model_validate(dumped) == parse


def test_warning_codes_are_closed_but_missing_sections_are_allowed() -> None:
    assert ParseWarning(code="SCANNED_PDF").code == "SCANNED_PDF"
    assert ParseWarning(code="MISSING_SECTION:experience").code == "MISSING_SECTION:experience"
    with pytest.raises(ValidationError, match="unknown warning code"):
        ParseWarning(code="SOMETHING_ELSE")


def test_resume_upload_validates_size_and_hash() -> None:
    upload = ResumeUpload(
        filename="resume.pdf",
        file_type="pdf",
        size_bytes=1024,
        sha256="A" * 64,
    )
    assert upload.sha256 == "a" * 64

    with pytest.raises(ValidationError):
        ResumeUpload(filename="resume.pdf", file_type="pdf", size_bytes=0, sha256="a" * 64)
    with pytest.raises(ValidationError, match="sha256"):
        ResumeUpload(filename="resume.pdf", file_type="pdf", size_bytes=10, sha256="abc")


def test_skill_mention_rejects_reversed_offsets() -> None:
    with pytest.raises(ValidationError, match="end must be greater"):
        SkillMention(
            raw="Python",
            skill_id="python",
            name="Python",
            category="language",
            start=10,
            end=4,
        )


def test_job_description_fixture_and_nested_validation() -> None:
    jd = JobDescription.model_validate(load_fixture("jd_backend_mid.json"))
    assert jd.role_family == RoleFamily.BACKEND
    assert jd.seniority == Seniority.MID
    assert jd.verified is True
    assert jd.requirements.required_skills == [
        "python",
        "fastapi",
        "postgresql",
        "docker",
        "aws",
    ]

    payload = load_fixture("jd_backend_mid.json")
    payload["requirements"]["required_skills"] = ["python", "python"]
    with pytest.raises(ValidationError, match="duplicate skill ids"):
        JobDescription.model_validate(payload)

    payload = load_fixture("jd_backend_mid.json")
    payload["unexpected"] = "rejected"
    with pytest.raises(ValidationError):
        JobDescription.model_validate(payload)


def test_corpus_manifest_matches_the_96_entry_target() -> None:
    manifest = CorpusManifest(
        corpus_version="1.0.0",
        generated_at="2026-11-09",
        total=96,
        by_family={family.value: 8 for family in ROLE_FAMILIES},
        by_seniority={"junior": 24, "mid": 48, "senior": 24},
    )
    assert sum(manifest.by_family.values()) == 96

    with pytest.raises(ValidationError, match="add up to total"):
        CorpusManifest(
            corpus_version="1.0.0",
            generated_at="2026-11-09",
            total=95,
            by_family={family.value: 8 for family in ROLE_FAMILIES},
        )


def test_ats_report_fixture_is_complete_and_consistent() -> None:
    report = ATSReport.model_validate(load_fixture("ats_report_backend.json"))
    assert report.total_score == 81.15
    assert report.weights.keyword_coverage == 30
    assert len(report.components) == 7

    payload = load_fixture("ats_report_backend.json")
    payload["components"].pop()
    with pytest.raises(ValidationError, match="component mismatch"):
        ATSReport.model_validate(payload)

    payload = load_fixture("ats_report_backend.json")
    payload["components"][0]["weighted_score"] = 19
    with pytest.raises(ValidationError, match="weighted_score"):
        ATSReport.model_validate(payload)

    payload = load_fixture("ats_report_backend.json")
    payload["total_score"] = 80
    with pytest.raises(ValidationError, match="total_score"):
        ATSReport.model_validate(payload)

    payload = load_fixture("ats_report_backend.json")
    payload["components"][0]["weight"] = 21
    payload["components"][0]["weighted_score"] = 18.9
    with pytest.raises(ValidationError, match="does not match ATSWeights"):
        ATSReport.model_validate(payload)


def test_curated_learning_resources_are_valid_and_known_skills() -> None:
    from app.intelligence.taxonomy import load_taxonomy
    from app.services.learning_resources import load_resources, resources_for

    resources = load_resources()
    known = load_taxonomy().by_id
    assert len(resources) >= 40
    assert all(skill in known for skill in resources)
    assert all(item.url.startswith("https://") for items in resources.values() for item in items)
    assert resources_for("python") and resources_for("not_a_skill") == []
