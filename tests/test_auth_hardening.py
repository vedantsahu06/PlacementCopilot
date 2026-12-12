"""Refresh-token rotation, logout, login throttling, rate limits, and production guards."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.services.auth import TokenService
from app.services.rate_limit import MemoryRateLimiter

FETCH = {"X-Requested-With": "fetch"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register", json={"email": email, "password": "correct horse 1"}
    )
    assert response.status_code == 201, response.text
    assert "refresh" not in response.text.lower()  # never in the body
    assert response.cookies.get("pc_refresh")
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _with_cookie(value: str | None) -> dict[str, str]:
    return {**FETCH, "Cookie": f"pc_refresh={value}"}


def test_refresh_rotates_and_detects_reuse(client: TestClient) -> None:
    _register(client, "rotate@example.com")
    first_cookie = client.cookies.get("pc_refresh")

    refreshed = client.post("/api/auth/refresh", headers=FETCH)
    assert refreshed.status_code == 200, refreshed.text
    second_cookie = client.cookies.get("pc_refresh")
    assert second_cookie and second_cookie != first_cookie
    access = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=access).status_code == 200

    # Replaying the rotated (old) token revokes the whole session family.
    client.cookies.clear()
    replay = client.post("/api/auth/refresh", headers=_with_cookie(first_cookie))
    assert replay.status_code == 401
    assert client.post("/api/auth/refresh", headers=_with_cookie(second_cookie)).status_code == 401


def test_refresh_needs_the_fetch_header_and_a_cookie(client: TestClient) -> None:
    _register(client, "header@example.com")
    assert client.post("/api/auth/refresh").status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/refresh", headers=FETCH).status_code == 401


def test_logout_revokes_the_refresh_token(client: TestClient) -> None:
    _register(client, "logout@example.com")
    cookie = client.cookies.get("pc_refresh")
    assert client.post("/api/auth/logout", headers=FETCH).status_code == 204
    client.cookies.clear()
    assert client.post("/api/auth/refresh", headers=_with_cookie(cookie)).status_code == 401


def test_login_is_throttled_after_repeated_failures(client: TestClient) -> None:
    _register(client, "throttle@example.com")
    limit = get_settings().login_max_failures
    for _ in range(limit):
        bad = client.post(
            "/api/auth/login", json={"email": "throttle@example.com", "password": "wrong pass"}
        )
        assert bad.status_code == 401
    blocked = client.post(
        "/api/auth/login", json={"email": "throttle@example.com", "password": "correct horse 1"}
    )
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "TOO_MANY_ATTEMPTS"
    assert int(blocked.headers["retry-after"]) > 0


def test_successful_login_resets_the_failure_count(client: TestClient) -> None:
    _register(client, "reset@example.com")
    for _ in range(get_settings().login_max_failures - 1):
        client.post("/api/auth/login", json={"email": "reset@example.com", "password": "nope nope"})
    ok = client.post(
        "/api/auth/login", json={"email": "reset@example.com", "password": "correct horse 1"}
    )
    assert ok.status_code == 200
    again = client.post(
        "/api/auth/login", json={"email": "reset@example.com", "password": "nope nope"}
    )
    assert again.status_code == 401


def test_tokens_without_access_type_are_rejected() -> None:
    import jwt

    service = TokenService("s" * 48, 30)
    forged = jwt.encode(
        {"sub": "u", "iat": 0, "exp": 10**10, "iss": "placement-copilot"}, "s" * 48, "HS256"
    )
    with pytest.raises(Exception, match="Invalid authentication token"):
        service.verify(forged)
    token, _ = service.issue("u")
    assert service.verify(token) == "u"


def test_llm_budget_returns_429_with_retry_after(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_requests_per_hour", 2)
    headers = _register(client, "budget@example.com")
    body = {"resume_id": "res_x", "role_family": "backend"}
    statuses = [
        client.post("/api/interviews", json=body, headers=headers).status_code for _ in range(3)
    ]
    # The first two pass the budget (and fail later: no LLM in tests); the third is cut off.
    assert 429 not in statuses[:2] and statuses[2] == 429
    blocked = client.post("/api/interviews", json=body, headers=headers)
    assert blocked.json()["code"] == "RATE_LIMITED" and "retry-after" in blocked.headers


def test_api_rate_limit_and_body_size_guard(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "api_requests_per_minute", 3)
    app.state.rate_limiter = MemoryRateLimiter()
    codes = [client.get("/api/roles").status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    assert client.get("/api/health").status_code == 200  # health is exempt

    monkeypatch.setattr(get_settings(), "api_requests_per_minute", 1000)
    monkeypatch.setattr(get_settings(), "max_request_bytes", 2048)
    big = client.post(
        "/api/copilot/chat",
        content=b"x" * 4096,
        headers={"content-type": "application/json"},
    )
    assert big.status_code == 413 and big.json()["code"] == "REQUEST_TOO_LARGE"


def test_production_refuses_unsafe_configuration() -> None:
    unsafe = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="production",
        debug=False,
        auth_mode="optional",
        storage_mode="auto",
    )
    problems = unsafe.production_problems()
    assert any("JWT_SECRET" in p for p in problems)
    assert any("AUTH_MODE" in p for p in problems)
    assert any("STORAGE_MODE" in p for p in problems)

    safe = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="production",
        debug=False,
        jwt_secret="x" * 40,
        storage_mode="mongo",
        mongodb_uri="mongodb://db:27017",
    )
    assert safe.effective_auth_mode == "required"  # the production default
    assert safe.secure_cookies is True
    assert safe.production_problems() == []
    local = Settings(_env_file=None, environment="test")  # type: ignore[call-arg]
    assert local.effective_auth_mode == "optional"
