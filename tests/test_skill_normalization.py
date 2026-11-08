from pathlib import Path

import pytest

from app.intelligence.taxonomy import Taxonomy, get_taxonomy

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def taxonomy() -> Taxonomy:
    return get_taxonomy()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("NodeJS", "nodejs"),
        ("node js", "nodejs"),
        ("NODE.JS", "nodejs"),
        ("Postgres", "postgresql"),
        ("POSTGRESQL", "postgresql"),
        ("psql", "postgresql"),
        ("k8s", "kubernetes"),
        ("EKS", "kubernetes"),
        ("CI/CD", "ci_cd"),
        ("cicd", "ci_cd"),
        ("continuous integration", "ci_cd"),
        ("scikit learn", "scikit_learn"),
        ("sklearn", "scikit_learn"),
        ("react.js", "react"),
        ("React Native", "react_native"),
        ("RESTful APIs", "rest"),
        ("C++17", "cpp"),
        ("C Sharp", "csharp"),
        ("Golang", "go"),
        ("R programming", "r"),
        ("AWS Lambda", "aws"),
        ("S3", "aws"),
        ("Google Cloud", "gcp"),
        ("Microsoft SQL Server", "sql_server"),
        ("Power BI", "power_bi"),
        ("Tailwind", "tailwindcss"),
        ("GitHub Actions", "github_actions"),
        ("Weights & Biases", "wandb"),
        ("OAuth 2.0", "oauth"),
        ("Chroma Cloud", "chromadb"),
        ("LangGraph", "langgraph"),
        ("FastAPI", "fastapi"),
        ("RStudio", "r"),
        ("I2C", "i2c"),
        ("TCP/IP", "tcp_ip"),
        ("BGP", "bgp"),
        ("Active Directory", "active_directory"),
        ("VMware", "vmware"),
        ("PowerShell", "powershell"),
        ("Shell scripting", "bash"),
    ],
)
def test_aliases_normalize_to_one_canonical_id(
    taxonomy: Taxonomy, text: str, expected: str
) -> None:
    assert taxonomy.skill_ids(text) == [expected]


@pytest.mark.parametrize(
    "variants",
    [
        ("Python", "python", "PYTHON"),
        ("FastAPI", "fastapi", "FASTAPI"),
        ("PostgreSQL", "postgres", "Postgres"),
        ("Kubernetes", "k8s", "K8S"),
        ("Docker", "docker", "DOCKER"),
        ("GitHub Actions", "github actions", "GH Actions"),
    ],
)
def test_case_and_alias_variants_are_table_stable(
    taxonomy: Taxonomy, variants: tuple[str, ...]
) -> None:
    canonical = {taxonomy.skill_ids(text)[0] for text in variants}
    assert len(canonical) == 1


def test_repeated_mentions_are_deduplicated_for_skill_ids(taxonomy: Taxonomy) -> None:
    text = "Python, python, PYTHON, and python3"
    assert len(taxonomy.match(text)) == 4
    assert taxonomy.skill_ids(text) == ["python"]


def test_resume_fixture_extracts_the_expected_backend_skills(taxonomy: Taxonomy) -> None:
    text = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")
    ids = set(taxonomy.skill_ids(text))
    expected = {
        "python",
        "javascript",
        "typescript",
        "sql",
        "bash",
        "fastapi",
        "django",
        "react",
        "nodejs",
        "express",
        "postgresql",
        "mongodb",
        "redis",
        "aws",
        "docker",
        "kubernetes",
        "github_actions",
        "ci_cd",
        "git",
        "github",
        "postman",
        "jira",
        "pytest",
        "langgraph",
        "chromadb",
        "computer_vision",
        "pytorch",
    }
    assert expected <= ids


def test_matches_are_deterministic_and_offsets_are_exact(taxonomy: Taxonomy) -> None:
    text = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")
    first = taxonomy.match(text)
    second = taxonomy.match(text)
    assert first == second
    for match in first:
        assert text[match.start : match.end] == match.raw
        assert match.skill_id in taxonomy.by_id
        assert 0.0 <= match.confidence <= 1.0
