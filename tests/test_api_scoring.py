from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from tests.file_factories import make_docx

FIXTURES = Path(__file__).parent / "fixtures"
RESUME_TEXT = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")


def upload_resume(client: TestClient) -> str:
    response = client.post(
        "/api/resumes",
        files={
            "file": (
                "arjun_mehta_resume.docx",
                make_docx(RESUME_TEXT),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["resume"]["resume_id"]


def first_backend_job(client: TestClient, seniority: str = "mid") -> dict:
    response = client.get(f"/api/roles/backend/jobs?seniority={seniority}")
    assert response.status_code == 200
    return response.json()[0]


def test_ats_score_uses_the_role_corpus_and_persists_a_report() -> None:
    with TestClient(app) as client:
        resume_id = upload_resume(client)
        response = client.post(
            "/api/ats/score",
            json={"resume_id": resume_id, "role_family": "backend"},
        )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["report_id"].startswith("ats_")
    assert report["resume_id"] == resume_id
    assert report["target_role_family"] == "backend"
    assert len(report["target_jd_ids"]) == 8
    assert len(report["components"]) == 7
    assert report["total_score"] == round(
        sum(item["weighted_score"] for item in report["components"]), 2
    )


def test_ats_score_can_target_one_job_and_one_seniority() -> None:
    with TestClient(app) as client:
        resume_id = upload_resume(client)
        job = first_backend_job(client)
        by_job = client.post(
            "/api/ats/score",
            json={
                "resume_id": resume_id,
                "role_family": "backend",
                "jd_id": job["id"],
            },
        )
        by_seniority = client.post(
            "/api/ats/score",
            json={
                "resume_id": resume_id,
                "role_family": "backend",
                "seniority": "mid",
            },
        )

    assert by_job.status_code == 200, by_job.text
    assert by_job.json()["target_jd_ids"] == [job["id"]]
    assert by_seniority.status_code == 200, by_seniority.text
    assert len(by_seniority.json()["target_jd_ids"]) == 4


def test_match_score_returns_six_dimensions_and_a_report_id() -> None:
    with TestClient(app) as client:
        resume_id = upload_resume(client)
        job = first_backend_job(client)
        response = client.post(
            "/api/match",
            json={"resume_id": resume_id, "jd_id": job["id"]},
        )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["report_id"].startswith("match_")
    assert report["target_jd_id"] == job["id"]
    assert len(report["components"]) == 6
    assert report["total_score"] == round(
        sum(item["weighted_score"] for item in report["components"]), 2
    )
    assert isinstance(report["strengths"], list)
    assert isinstance(report["gaps"], list)


def test_scoring_rejects_missing_resume_job_and_mismatched_family() -> None:
    with TestClient(app) as client:
        resume_id = upload_resume(client)
        job = first_backend_job(client)

        missing_resume = client.post(
            "/api/ats/score",
            json={"resume_id": "res_missing", "role_family": "backend"},
        )
        missing_job = client.post(
            "/api/match",
            json={"resume_id": resume_id, "jd_id": "jd_missing"},
        )
        mismatch = client.post(
            "/api/ats/score",
            json={
                "resume_id": resume_id,
                "role_family": "frontend",
                "jd_id": job["id"],
            },
        )

    assert missing_resume.status_code == 404
    assert missing_job.status_code == 404
    assert mismatch.status_code == 400


def test_readiness_reports_the_memory_demo_store() -> None:
    with TestClient(app) as client:
        response = client.get("/api/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["storage"] == "memory"
    assert body["persistent"] is False
