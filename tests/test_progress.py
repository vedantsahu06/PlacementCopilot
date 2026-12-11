"""Progress tracking and memory endpoints."""

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.career import RoadmapDraft, RoadmapItemDraft
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fakes import FakeLLM
from tests.file_factories import make_docx


def _user(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/auth/register", json={"email": email, "password": "long enough 1"})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_progress_requires_sign_in() -> None:
    with TestClient(app) as client:
        assert client.get("/api/progress").status_code == 401
        assert client.get("/api/memory").status_code == 401


def test_marking_skills_complete_tracks_the_accepted_roadmap() -> None:
    with TestClient(app) as client:
        headers = _user(client, "progress@example.com")
        upload = client.post(
            "/api/resumes",
            files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)},
            headers=headers,
        )
        resume_id = upload.json()["resume"]["resume_id"]
        gap = client.post(
            "/api/skill-gaps",
            json={"resume_id": resume_id, "role_family": "backend"},
            headers=headers,
        ).json()
        missing = gap["missing_common"] + gap["missing_specific"]

        app.state.llm = FakeLLM(
            {
                RoadmapDraft: lambda _user: RoadmapDraft(
                    summary="plan",
                    items=[RoadmapItemDraft(skill_id=s, topics=["basics"]) for s in missing],
                )
            }
        )
        try:
            roadmap = client.post(
                "/api/roadmaps",
                json={
                    "resume_id": resume_id,
                    "skill_gap_id": gap["report_id"],
                    "weeks": 12,
                    "hours_per_week": 10,
                },
                headers=headers,
            )
            assert roadmap.status_code == 200, roadmap.text
        finally:
            app.state.llm = None
        body = roadmap.json()
        accepted = client.post(
            f"/api/roadmaps/{body['roadmap_id']}/status",
            json={"status": "accepted"},
            headers=headers,
        )
        assert accepted.status_code == 200

        first = sorted(body["items"], key=lambda i: i["order"])[0]["skill_id"]
        progress = client.post(
            "/api/progress/update", json={"skill_id": first}, headers=headers
        ).json()
        assert progress["roadmap"]["completed_items"] == 1
        assert progress["roadmap"]["next_skill_id"] != first
        assert first in progress["profile"]["completed_skill_ids"]

        undone = client.post(
            "/api/progress/update", json={"skill_id": first, "completed": False}, headers=headers
        ).json()
        assert undone["roadmap"]["completed_items"] == 0

        bad = client.post("/api/progress/update", json={"skill_id": "nope"}, headers=headers)
        assert bad.status_code == 422

        assert client.delete("/api/memory", headers=headers).status_code == 204
        assert client.get("/api/progress", headers=headers).json()["roadmap"] is None
