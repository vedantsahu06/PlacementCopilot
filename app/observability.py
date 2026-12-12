"""Logging setup and per-request context.

* Every log line carries the request ID (``X-Request-ID`` from the client, or a new one),
  so one API call can be followed through agents, tools, and the LLM wrapper.
* ``LOG_FORMAT=json`` emits one JSON object per line for log aggregators; ``text`` is
  for local development.
* Request logs record method, path template, status, and latency only: never bodies,
  headers, tokens, or resume text.
* Defence in depth: every formatted line passes through ``redact``, which masks JWTs,
  bearer tokens, Google API keys, credentials in connection strings, and email
  addresses, in case one reaches a log through an exception message.
* Log messages use an ``event.name key=value`` convention; the JSON formatter lifts the
  event name and the key=value pairs into fields so logs can be queried.
"""

import json
import logging
import re
import time
from contextvars import ContextVar
from typing import Any
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.metrics import metrics

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
logger = logging.getLogger("app.request")


_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"), "<jwt>"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer <token>"),
    (re.compile(r"AIza[0-9A-Za-z_-]{30,}"), "<api-key>"),
    (re.compile(r"(?i)\b(mongodb(?:\+srv)?|postgres(?:ql)?|redis)://[^\s:@/]+:[^\s@/]+@"),
     r"\1://<user>:<password>@"),
    (re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)=([^\s&,;]+)"), r"\1=<redacted>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
]  # fmt: skip
_EVENT = re.compile(r"^([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)(?:\s|$)")
_FIELD = re.compile(r"\b([a-z_][a-z0-9_]*)=(\S+)")


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = redact(record.getMessage())
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": message,
        }
        event = _EVENT.match(message)
        if event:
            payload["event"] = event.group(1)
            fields = dict(_FIELD.findall(message))
            if fields:
                payload["fields"] = fields
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    handler = logging.StreamHandler()
    handler.addFilter(_RequestIdFilter())
    if fmt == "json":
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(
            _RedactingFormatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s")
        )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Third-party request logs can include full URLs and payload sizes; keep them quiet.
    for noisy in ("httpx", "httpcore", "pymongo", "google_genai", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def route_template(scope: Scope) -> str | None:
    """The matched route's path template, with the ``/api`` include prefix restored.

    Routers are included under ``/api``, but the route on the scope carries the path
    relative to its router, so ``/api/health`` and ``/health`` would otherwise share
    a label.
    """

    template = getattr(scope.get("route"), "path", None)
    if not template:
        return None
    raw = scope.get("path", "")
    if raw.startswith("/api/") and not template.startswith("/api"):
        template = "/api" + template
    return template


class RequestContextMiddleware:
    """Pure ASGI middleware (does not buffer streaming responses)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _SAFE_ID.match(incoming) else uuid4().hex
        token = request_id_var.set(request_id)
        # Also on the scope: Starlette runs the catch-all 500 handler outside this
        # middleware, after the context variable has been reset.
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            raw_path = scope.get("path", "")
            template = route_template(scope)
            path = template or raw_path
            elapsed = time.perf_counter() - started
            # Unmatched paths share one label so scanners cannot blow up cardinality.
            label = template or "unmatched"
            method = str(scope.get("method"))
            metrics.inc("http_requests_total", route=label, method=method, status=str(status))
            metrics.observe("http_request_duration_seconds", elapsed, route=label)
            if not path.startswith("/assets"):
                logger.info(
                    "%s %s %s %.0fms",
                    scope.get("method"),
                    path,
                    status,
                    elapsed * 1000,
                )
            request_id_var.reset(token)
