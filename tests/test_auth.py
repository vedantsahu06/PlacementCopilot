"""Registration, login, tokens, and per-user isolation over HTTP."""

import time

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services.auth import AuthError, TokenService, hash_password, verify_password
from tests.agent_helpers import DOCX_MIME, RESUME_TEXT
from tests.file_factories import make_docx


def _register(client: TestClient, email: str, password: str = "correct horse 1") -> str:
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    body = response.json()
    assert "password_hash" not in body["user"]
    return body["access_token"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _upload(client: TestClient, headers: dict[str, str] | None = None) -> str:
    response = client.post(
        "/api/resumes",
        files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)},
        headers=headers or {},
    )
    assert response.status_code == 201, response.text
    return response.json()["resume"]["resume_id"]


def test_password_hashing_round_trip() -> None:
    encoded = hash_password("s3cret-pass")
    assert encoded.startswith("scrypt$") and "s3cret-pass" not in encoded
    assert verify_password("s3cret-pass", encoded)
    assert not verify_password("wrong", encoded)
    assert not verify_password("s3cret-pass", "garbage")
    assert hash_password("same") != hash_password("same")  # salted


def test_tokens_reject_tampering_other_secrets_and_expiry() -> None:
    tokens = TokenService("secret-a" * 4, ttl_minutes=5)
    token, expires = tokens.issue("usr_1")
    assert tokens.verify(token) == "usr_1" and expires == 300
    with pytest.raises(AuthError):
        TokenService("secret-b" * 4, 5).verify(token)
    with pytest.raises(AuthError):
        tokens.verify(token[:-2] + "xx")
    expired = TokenService("secret-a" * 4, ttl_minutes=5)
    expired.ttl = expired.ttl * -1
    stale, _ = expired.issue("usr_1")
    time.sleep(0.01)
    with pytest.raises(AuthError, match="expired"):
        tokens.verify(stale)


def test_register_login_me() -> None:
    with TestClient(app) as client:
        token = _register(client, "Ada@Example.com")
        me = client.get("/api/auth/me", headers=_auth(token))
        assert me.status_code == 200 and me.json()["email"] == "ada@example.com"

        again = client.post(
            "/api/auth/register", json={"email": "ada@example.com", "password": "another pass"}
        )
        assert again.status_code == 409 and again.json()["code"] == "EMAIL_TAKEN"

        login = client.post(
            "/api/auth/login", json={"email": "ADA@example.com", "password": "correct horse 1"}
        )
        assert login.status_code == 200 and login.json()["access_token"]

        wrong = client.post(
            "/api/auth/login", json={"email": "ada@example.com", "password": "nope nope"}
        )
        unknown = client.post(
            "/api/auth/login", json={"email": "who@example.com", "password": "nope nope"}
        )
        # Same response whether the email exists or not.
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json()["detail"] == unknown.json()["detail"]

        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/me", headers=_auth("not-a-token")).status_code == 401


def test_short_passwords_and_bad_emails_are_rejected() -> None:
    with TestClient(app) as client:
        short = client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"})
        bad = client.post(
            "/api/auth/register", json={"email": "not-an-email", "password": "long enough 1"}
        )
        assert short.status_code == bad.status_code == 422


def test_resumes_and_reports_are_isolated_between_users() -> None:
    with TestClient(app) as client:
        alice = _auth(_register(client, "alice@example.com"))
        bob = _auth(_register(client, "bob@example.com"))
        resume_id = _upload(client, alice)

        assert client.get(f"/api/resumes/{resume_id}", headers=alice).status_code == 200
        for headers in (bob, {}):
            assert client.get(f"/api/resumes/{resume_id}", headers=headers).status_code == 404
            score = client.post(
                "/api/ats/score",
                json={"resume_id": resume_id, "role_family": "backend"},
                headers=headers,
            )
            assert score.status_code == 404

        report = client.post(
            "/api/ats/score", json={"resume_id": resume_id, "role_family": "backend"}, headers=alice
        )
        assert report.status_code == 200
        report_id = report.json()["report_id"]
        assert client.get(f"/api/ats/reports/{report_id}", headers=alice).status_code == 200
        hidden = client.get(f"/api/ats/reports/{report_id}", headers=bob)
        assert hidden.status_code == 404 and hidden.json()["code"] == "REPORT_NOT_FOUND"

        gap = client.post(
            "/api/skill-gaps", json={"resume_id": resume_id, "role_family": "backend"}, headers=bob
        )
        assert gap.status_code == 404


def test_agent_threads_are_scoped_to_their_owner() -> None:
    with TestClient(app) as client:
        alice = _auth(_register(client, "carol@example.com"))
        bob = _auth(_register(client, "dan@example.com"))
        resume_id = _upload(client, alice)

        denied = client.post(
            "/api/agent/runs",
            json={"message": "ATS score for backend", "resume_id": resume_id},
            headers=bob,
        )
        assert denied.status_code == 404

        run = client.post(
            "/api/agent/runs",
            json={"message": "ATS score for backend", "resume_id": resume_id, "thread_id": "t1"},
            headers=alice,
        )
        assert run.status_code == 200, run.text
        assert client.get("/api/agent/threads/t1", headers=alice).status_code == 200
        assert client.get("/api/agent/threads/t1", headers=bob).status_code == 404


def test_required_mode_blocks_anonymous_access(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "auth_mode", "required")
    with TestClient(app) as client:
        anonymous = client.post(
            "/api/resumes", files={"file": ("r.docx", make_docx(RESUME_TEXT), DOCX_MIME)}
        )
        assert anonymous.status_code == 401
        assert client.get("/health").status_code == 200
        token = _register(client, "erin@example.com")
        assert _upload(client, _auth(token))
