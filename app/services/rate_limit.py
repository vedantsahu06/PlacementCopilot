"""Fixed-window rate limiting shared by login throttling, API limits, and LLM budgets.

Two backends with one contract:

* ``MongoRateLimiter``: one document per (bucket, key, window) incremented with an
  atomic ``find_one_and_update(..., upsert=True)``, so limits hold across processes and
  instances. A TTL index on ``expires_at`` deletes old windows.
* ``MemoryRateLimiter``: the same semantics in-process, for tests and local demos.

Keys are user IDs (``u:<id>``) or client IPs (``ip:<addr>``); raw emails are hashed
before they become keys so the collection never stores them.
"""

import asyncio
import hashlib
import logging
import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pymongo import ASCENDING, ReturnDocument

from app.db.mongo import get_db

logger = logging.getLogger(__name__)

COLLECTION = "rate_limits"


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    count: int
    limit: int
    retry_after: int  # seconds until the current window ends


class RateLimiter(Protocol):
    async def initialize(self) -> None: ...

    async def hit(self, bucket: str, key: str, limit: int, window_seconds: int) -> RateDecision:
        """Count one event and say whether it is within ``limit`` for this window."""
        ...

    async def count(self, bucket: str, key: str, window_seconds: int) -> int:
        """Events counted so far in the current window (without counting a new one)."""
        ...

    async def reset(self, bucket: str, key: str, window_seconds: int) -> None: ...


def _window(window_seconds: int, now: float | None = None) -> tuple[int, int]:
    now = time.time() if now is None else now
    start = int(now // window_seconds) * window_seconds
    return start, start + window_seconds


def _retry_after(end: int) -> int:
    return max(1, math.ceil(end - time.time()))


def hashed(value: str) -> str:
    """Stable, non-reversible key part for values such as email addresses."""

    return hashlib.sha256(value.encode()).hexdigest()[:24]


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._counts: dict[str, tuple[int, int]] = {}  # id -> (count, window_end)
        self._lock = asyncio.Lock()

    async def initialize(self) -> None:
        return None

    async def hit(self, bucket: str, key: str, limit: int, window_seconds: int) -> RateDecision:
        start, end = _window(window_seconds)
        doc_id = f"{bucket}:{key}:{start}"
        async with self._lock:
            count = self._counts.get(doc_id, (0, end))[0] + 1
            self._counts[doc_id] = (count, end)
            if len(self._counts) > 50_000:
                self._evict()
        return RateDecision(count <= limit, count, limit, _retry_after(end))

    async def count(self, bucket: str, key: str, window_seconds: int) -> int:
        start, _ = _window(window_seconds)
        return self._counts.get(f"{bucket}:{key}:{start}", (0, 0))[0]

    async def reset(self, bucket: str, key: str, window_seconds: int) -> None:
        start, _ = _window(window_seconds)
        self._counts.pop(f"{bucket}:{key}:{start}", None)

    def _evict(self) -> None:
        now = time.time()
        for doc_id in [k for k, (_, end) in self._counts.items() if end <= now]:
            del self._counts[doc_id]


class MongoRateLimiter:
    def __init__(self, collection: Any) -> None:
        self.collection = collection

    @classmethod
    def from_db(cls) -> "MongoRateLimiter":
        return cls(get_db()[COLLECTION])

    async def initialize(self) -> None:
        await self.collection.create_index(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_rate_window"
        )

    async def hit(self, bucket: str, key: str, limit: int, window_seconds: int) -> RateDecision:
        start, end = _window(window_seconds)
        document = await self.collection.find_one_and_update(
            {"_id": f"{bucket}:{key}:{start}"},
            {
                "$inc": {"count": 1},
                "$setOnInsert": {"expires_at": datetime.fromtimestamp(end, UTC)},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        count = int(document["count"])
        return RateDecision(count <= limit, count, limit, _retry_after(end))

    async def count(self, bucket: str, key: str, window_seconds: int) -> int:
        start, _ = _window(window_seconds)
        document = await self.collection.find_one({"_id": f"{bucket}:{key}:{start}"})
        return int(document["count"]) if document else 0

    async def reset(self, bucket: str, key: str, window_seconds: int) -> None:
        start, _ = _window(window_seconds)
        await self.collection.delete_one({"_id": f"{bucket}:{key}:{start}"})
