"""Request IDs and safe error responses."""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.errors import register_error_handlers
from app.main import app
from app.observability import RequestContextMiddleware


def test_request_id_is_echoed_or_generated() -> None:
    with TestClient(app) as client:
        echoed = client.get("/health", headers={"X-Request-ID": "abc-123"})
        assert echoed.headers["x-request-id"] == "abc-123"
        generated = client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})
        assert generated.headers["x-request-id"] != "bad id\nwith newline"
        assert len(generated.headers["x-request-id"]) == 32


def test_unhandled_errors_hide_internals(caplog: pytest.LogCaptureFixture) -> None:
    probe = FastAPI()
    probe.add_middleware(RequestContextMiddleware)
    register_error_handlers(probe)

    @probe.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    with TestClient(probe, raise_server_exceptions=False) as client:
        with caplog.at_level(logging.ERROR):
            response = client.get("/boom", headers={"X-Request-ID": "req-9"})
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "INTERNAL_ERROR" and body["request_id"] == "req-9"
    assert "secret internal detail" not in response.text
    assert "secret internal detail" in caplog.text


def test_redaction_masks_secrets_in_text_and_json_logs() -> None:
    import json as _json

    from app.observability import _JsonFormatter, redact

    line = (
        "auth.debug header=Bearer abcdefghijklmnop "
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1In0.c2lnbmF0dXJlMTIz "
        "uri=mongodb+srv://bob:hunter2@cluster0.example.net/db "
        "key=AIzaSyA1234567890abcdefghijklmnopqrstuv password=hunter2 email=a.b@example.com"
    )
    cleaned = redact(line)
    for secret in ("abcdefghijklmnop", "c2lnbmF0dXJlMTIz", "hunter2", "AIzaSyA123", "a.b@example"):
        assert secret not in cleaned

    record = logging.LogRecord("x", logging.INFO, __file__, 1, line, None, None)
    payload = _json.loads(_JsonFormatter().format(record))
    assert payload["event"] == "auth.debug"
    assert payload["fields"]["password"] == "<redacted>"
    assert "hunter2" not in _json.dumps(payload)


def test_metrics_count_requests_and_are_closed_in_production(monkeypatch) -> None:
    from app.config import get_settings
    from app.metrics import metrics

    metrics.reset()
    with TestClient(app) as client:
        client.get("/api/health")
        client.get("/health")
        missing = client.get("/api/nope-not-a-route")
        # An unknown API path is a JSON 404, never the web app's HTML.
        assert missing.status_code == 404
        assert missing.headers["content-type"].startswith("application/json")
        body = client.get("/api/metrics").text
        assert 'http_requests_total{method="GET",route="/api/health",status="200"} 1' in body
        assert 'http_requests_total{method="GET",route="/health",status="200"} 1' in body
        assert "nope-not-a-route" not in body  # raw paths never become labels

        monkeypatch.setenv("ENVIRONMENT", "production")
        get_settings.cache_clear()
        try:
            assert client.get("/api/metrics").status_code == 404
            monkeypatch.setenv("METRICS_TOKEN", "t0ken-for-tests")
            get_settings.cache_clear()
            assert client.get("/api/metrics").status_code == 404
            ok = client.get("/api/metrics", headers={"Authorization": "Bearer t0ken-for-tests"})
            assert ok.status_code == 200 and "http_requests_total" in ok.text
        finally:
            monkeypatch.delenv("ENVIRONMENT")
            monkeypatch.delenv("METRICS_TOKEN")
            get_settings.cache_clear()


def test_usage_reports_the_callers_llm_allowance() -> None:
    with TestClient(app) as client:
        assert client.get("/api/usage").status_code == 401
        registered = client.post(
            "/api/auth/register", json={"email": "usage@example.com", "password": "correct horse 1"}
        )
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        usage = client.get("/api/usage", headers=headers).json()
        assert usage["llm_hour"]["used"] == 0
        assert usage["llm_day"]["limit"] >= usage["llm_hour"]["limit"]
