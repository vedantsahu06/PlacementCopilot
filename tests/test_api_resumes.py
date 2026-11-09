from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from tests.file_factories import make_docx

FIXTURES = Path(__file__).parent / "fixtures"
RESUME_TEXT = (FIXTURES / "resumes" / "backend_junior.txt").read_text(encoding="utf-8")


def upload_resume(client: TestClient) -> dict:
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
    return response.json()


def test_upload_get_and_correct_resume_round_trip() -> None:
    with TestClient(app) as client:
        body = upload_resume(client)
        resume_id = body["resume"]["resume_id"]

        assert resume_id.startswith("res_")
        assert body["parse_version"] == 1
        assert body["parse"]["resume_id"] == resume_id
        assert body["parse"]["contact"]["name"] == "Arjun Mehta"
        assert body["parse"]["contact"]["email"] == "arjun.mehta@example.com"
        assert body["resume"]["text_hash"] == body["parse"]["text_hash"]
        assert body["resume"]["text"] != ""

        fetched = client.get(f"/api/resumes/{resume_id}")
        assert fetched.status_code == 200
        assert fetched.json()["resume"]["resume_id"] == resume_id

        corrected = client.patch(
            f"/api/resumes/{resume_id}",
            json={
                "contact": {
                    "name": "Arjun Mehta",
                    "email": "arjun.corrected@example.com",
                },
                "summary": "Corrected backend engineer summary.",
                "skill_ids": ["python", "fastapi", "postgresql", "docker", "aws"],
                "mark_reviewed": True,
            },
        )
        assert corrected.status_code == 200, corrected.text
        updated = corrected.json()

        assert updated["parse_version"] == 2
        assert updated["parse"]["needs_review"] is False
        assert updated["parse"]["contact"]["email"] == "arjun.corrected@example.com"
        assert updated["parse"]["contact"]["phone"] == "+91 98765 43210"
        assert updated["parse"]["summary"] == "Corrected backend engineer summary."
        assert [skill["skill_id"] for skill in updated["parse"]["skills"]] == [
            "python",
            "fastapi",
            "postgresql",
            "docker",
            "aws",
        ]


def test_upload_rejects_an_unsupported_file_type() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/resumes",
            files={"file": ("resume.txt", b"not a resume", "text/plain")},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "UNSUPPORTED_FILE_TYPE"


def test_missing_resume_returns_404() -> None:
    with TestClient(app) as client:
        response = client.get("/api/resumes/res_missing")

    assert response.status_code == 404


def test_corrections_reject_an_unknown_skill_id() -> None:
    with TestClient(app) as client:
        body = upload_resume(client)
        response = client.patch(
            f"/api/resumes/{body['resume']['resume_id']}",
            json={"skill_ids": ["python", "not_a_real_skill"]},
        )

    assert response.status_code == 422
    assert "unknown skill id" in response.json()["detail"]


def test_corrections_reject_duplicate_skill_ids() -> None:
    with TestClient(app) as client:
        body = upload_resume(client)
        response = client.patch(
            f"/api/resumes/{body['resume']['resume_id']}",
            json={"skill_ids": ["python", "python"]},
        )

    assert response.status_code == 422
