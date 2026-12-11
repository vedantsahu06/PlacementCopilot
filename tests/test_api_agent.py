from fastapi.testclient import TestClient

from app.main import app
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.file_factories import make_docx


def _upload(client: TestClient) -> str:
    response = client.post(
        "/api/resumes",
        files={"file": ("resume.docx", make_docx(RESUME_TEXT), DOCX_MIME)},
    )
    assert response.status_code == 201, response.text
    return response.json()["resume"]["resume_id"]


def test_agent_run_and_thread_readback() -> None:
    with TestClient(app) as client:
        resume_id = _upload(client)
        run = client.post(
            "/api/agent/runs",
            json={"message": "Run an ATS score for backend", "resume_id": resume_id},
        )
        assert run.status_code == 200, run.text
        body = run.json()
        assert body["status"] == "completed"
        assert body["artifacts"]["ats_report_id"].startswith("ats_")

        thread = client.get(f"/api/agent/threads/{body['thread_id']}")
        assert thread.status_code == 200
        assert thread.json()["intent"] == "ats_score"

        report = client.get(f"/api/ats/reports/{body['artifacts']['ats_report_id']}")
        assert report.status_code == 200


def test_agent_unknown_thread_is_a_clean_404() -> None:
    with TestClient(app) as client:
        response = client.get("/api/agent/threads/thread_missing")
        resume = client.post("/api/agent/threads/thread_missing/resume", json={"approved": True})
    assert response.status_code == 404
    assert response.json()["code"] == "AGENT_THREAD_NOT_FOUND"
    assert resume.status_code == 404


def test_agent_rejects_an_empty_message() -> None:
    with TestClient(app) as client:
        response = client.post("/api/agent/runs", json={"message": ""})
    assert response.status_code == 422
