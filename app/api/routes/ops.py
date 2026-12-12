"""Operational endpoints: Prometheus metrics and the caller's own LLM usage."""

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.api.deps import get_rate_limiter, require_user
from app.config import get_settings
from app.metrics import metrics
from app.schemas.common import SchemaModel

router = APIRouter(tags=["system"])


@router.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
async def read_metrics(request: Request) -> PlainTextResponse:
    """Prometheus text format. Needs METRICS_TOKEN in production; open in development."""

    settings = get_settings()
    token = settings.metrics_token
    if token:
        supplied = request.headers.get("authorization", "")
        if not hmac.compare_digest(supplied.encode(), f"Bearer {token}".encode()):
            raise HTTPException(status_code=404)
    elif settings.is_production:
        raise HTTPException(status_code=404)  # not exposed without a token
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")


class UsageWindow(SchemaModel):
    used: int
    limit: int


class UsageResponse(SchemaModel):
    """AI requests you have used against your allowance."""

    rate_limits_enabled: bool
    llm_hour: UsageWindow
    llm_day: UsageWindow


@router.get("/usage", response_model=UsageResponse)
async def read_usage(
    request: Request, user: Annotated[str, Depends(require_user)]
) -> UsageResponse:
    settings = get_settings()
    limiter = get_rate_limiter(request)
    key = f"u:{user}"
    return UsageResponse(
        rate_limits_enabled=settings.rate_limit_enabled,
        llm_hour=UsageWindow(
            used=await limiter.count("llm_hour", key, 3600), limit=settings.llm_requests_per_hour
        ),
        llm_day=UsageWindow(
            used=await limiter.count("llm_day", key, 86400), limit=settings.llm_requests_per_day
        ),
    )
