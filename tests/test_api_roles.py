from fastapi.testclient import TestClient

from app.main import app


def test_roles_endpoint_lists_all_twelve_families() -> None:
    with TestClient(app) as client:
        response = client.get("/api/roles")

    assert response.status_code == 200
    roles = response.json()
    assert len(roles) == 12
    backend = next(role for role in roles if role["role_family"] == "backend")
    assert backend["total"] == 8
    assert backend["label"] == "Backend Engineering"
    assert backend["by_seniority"] == {"junior": 2, "mid": 4, "senior": 2}
    assert backend["top_required_skills"]


def test_role_jobs_can_be_filtered_by_seniority() -> None:
    with TestClient(app) as client:
        all_jobs = client.get("/api/roles/backend/jobs")
        mid_jobs = client.get("/api/roles/backend/jobs?seniority=mid")

    assert all_jobs.status_code == 200
    assert len(all_jobs.json()) == 8
    assert mid_jobs.status_code == 200
    assert len(mid_jobs.json()) == 4
    assert {job["seniority"] for job in mid_jobs.json()} == {"mid"}
    first = mid_jobs.json()[0]
    assert first["required_skills"]
    assert first["source_url"].startswith("https://himalayas.app/")


def test_role_insights_endpoint_respects_top_n() -> None:
    with TestClient(app) as client:
        response = client.get("/api/roles/backend/insights?top_n=5")

    assert response.status_code == 200
    body = response.json()
    assert body["role_family"] == "backend"
    assert body["total"] == 8
    assert len(body["top_required_skills"]) == 5
    assert len(body["top_preferred_skills"]) <= 5
    assert sum(body["by_seniority"].values()) == 8


def test_role_endpoints_reject_an_unknown_family() -> None:
    with TestClient(app) as client:
        response = client.get("/api/roles/blockchain/insights")

    assert response.status_code == 422
