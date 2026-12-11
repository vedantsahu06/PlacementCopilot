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
