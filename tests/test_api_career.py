"""Career endpoints over HTTP, with the LLM replaced by a scripted fake."""

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.career import (
    BulletRewriteDraft,
    BulletRewriteSetDraft,
    RoadmapDraft,
    RoadmapItemDraft,
)
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.fakes import FakeLLM
from tests.file_factories import make_docx


def _upload(client: TestClient) -> str:
    response = client.post(
        "/api/resumes", files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)}
    )
    assert response.status_code == 201, response.text
    return response.json()["resume"]["resume_id"]


def test_llm_endpoints_return_503_when_generation_is_disabled() -> None:
    with TestClient(app) as client:
        resume_id = _upload(client)
        response = client.post(
            "/api/roadmaps", json={"resume_id": resume_id, "role_family": "backend"}
        )
    assert response.status_code == 503


def test_jd_search_and_skill_gap() -> None:
    with TestClient(app) as client:
        search = client.post("/api/jds/search", json={"text": "kubernetes terraform", "top_k": 3})
        assert search.status_code == 200
        body = search.json()
        assert len(body["results"]) == 3
        assert body["retriever"] == "lexical"

        resume_id = _upload(client)
        gap = client.post(
            "/api/skill-gaps", json={"resume_id": resume_id, "role_family": "backend"}
        )
        assert gap.status_code == 200, gap.text
        report_id = gap.json()["report_id"]
        assert client.get(f"/api/skill-gaps/{report_id}").status_code == 200
        assert client.get("/api/skill-gaps/gap_missing").json()["code"] == "ARTIFACT_NOT_FOUND"


def test_roadmap_and_improvement_flow_with_fake_llm() -> None:
    fake = FakeLLM(
        {
            RoadmapDraft: RoadmapDraft(
                summary="plan", items=[RoadmapItemDraft(skill_id="java", topics=["jvm"])]
            ),
            BulletRewriteSetDraft: BulletRewriteSetDraft(
                rewrites=[
                    BulletRewriteDraft(
                        ref_id="b1", rewritten="Delivered [X] backend fixes", rationale="r"
                    )
                ]
            ),
        }
    )
    with TestClient(app) as client:
        app.state.llm = fake
        try:
            resume_id = _upload(client)
            roadmap = client.post(
                "/api/roadmaps",
                json={"resume_id": resume_id, "role_family": "backend", "weeks": 10},
            )
            assert roadmap.status_code == 200, roadmap.text
            roadmap_id = roadmap.json()["roadmap_id"]
            accepted = client.post(
                f"/api/roadmaps/{roadmap_id}/status", json={"status": "accepted"}
            )
            assert accepted.json()["status"] == "accepted"

            proposal = client.post("/api/improvements", json={"resume_id": resume_id})
            assert proposal.status_code == 200, proposal.text
            improvement_id = proposal.json()["improvement_id"]
            decision = client.post(
                f"/api/improvements/{improvement_id}/decision", json={"approved": True}
            )
            assert decision.json()["status"] == "applied"
            resume = client.get(f"/api/resumes/{resume_id}").json()
            assert resume["parse_version"] == 2
        finally:
            app.state.llm = None
