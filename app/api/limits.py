"""Request-level guards applied to every ``/api`` call before routing.

* Body size: a declared ``Content-Length`` above ``MAX_REQUEST_BYTES`` is refused with
  413 before the body is read. Upload routes also read at most their own limit + 1 byte,
  so a chunked body without a length cannot exhaust memory either.
* Request rate: ``API_REQUESTS_PER_MINUTE`` per client IP. Per-user and LLM budgets are
  enforced by the ``llm_budget`` dependency on the endpoints that spend quota.

Pure ASGI (no response buffering), so streaming endpoints are unaffected.
"""

import json
import logging

from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings
from app.metrics import metrics

logger = logging.getLogger(__name__)

_EXEMPT = ("/api/health", "/api/ready")


class RequestLimitsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path: str = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api") or path in _EXEMPT:
            await self.app(scope, receive, send)
            return
        settings = get_settings()

        headers = dict(scope.get("headers") or [])
        declared = headers.get(b"content-length")
        if (
            declared is not None
            and declared.isdigit()
            and int(declared) > settings.max_request_bytes
        ):
            await _reject(send, 413, "REQUEST_TOO_LARGE", "The request body is too large.")
            return

        limiter = getattr(scope["app"].state, "rate_limiter", None) if "app" in scope else None
        if settings.rate_limit_enabled and limiter is not None:
            client = scope.get("client")
            ip = client[0] if client else "unknown"
            decision = await limiter.hit(
                "api_minute", f"ip:{ip}", settings.api_requests_per_minute, 60
            )
            if not decision.allowed:
                logger.warning("rate_limit.api_blocked path=%s", path)
                metrics.inc("rate_limited_total", bucket="api_minute")
                await _reject(
                    send,
                    429,
                    "RATE_LIMITED",
                    "Too many requests. Slow down and try again shortly.",
                    retry_after=decision.retry_after,
                )
                return

        await self.app(scope, receive, send)


async def _reject(
    send: Send, status: int, code: str, detail: str, retry_after: int | None = None
) -> None:
    body = json.dumps({"detail": detail, "code": code}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if retry_after is not None:
        headers.append((b"retry-after", str(retry_after).encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
