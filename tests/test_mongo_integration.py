"""Atomicity checks against a real MongoDB server.

Skipped unless TEST_MONGODB_URI points at a disposable server (CI runs one as a service
container). Each run uses a fresh database and drops it afterwards. Never point this at
a database that holds real data.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.db.repositories.artifact_repository import ArtifactKind, ArtifactRepository
from app.services.auth import MongoRefreshStore, RefreshRecord
from app.services.rate_limit import MongoRateLimiter

URI = os.environ.get("TEST_MONGODB_URI")
pytestmark = pytest.mark.skipif(not URI, reason="TEST_MONGODB_URI is not set")


@pytest.fixture
async def database() -> AsyncIterator[Any]:
    from pymongo import AsyncMongoClient

    client: AsyncMongoClient[Any] = AsyncMongoClient(URI, serverSelectionTimeoutMS=5000)
    name = f"pc_test_{uuid4().hex[:12]}"
    try:
        yield client[name]
    finally:
        await client.drop_database(name)
        await client.close()


async def test_artifact_compare_and_set(database: Any) -> None:
    repo = ArtifactRepository(database)
    kind = ArtifactKind.ROADMAP
    await repo.put(kind, "rmap_1", {"n": 1}, owner_id="a", resume_id="r")
    found = await repo.get_versioned(kind, "rmap_1")
    assert found is not None
    _, owner, rev = found
    assert (owner, rev) == ("a", 1)

    # Eight writers race from the same revision: exactly one wins.
    wins = await asyncio.gather(
        *(
            repo.replace_if(kind, "rmap_1", {"n": i}, owner_id="a", expected_rev=rev)
            for i in range(8)
        )
    )
    assert wins.count(True) == 1
    assert not await repo.replace_if(kind, "rmap_1", {"n": 9}, owner_id="b", expected_rev=2)


async def test_documents_without_a_revision_can_be_claimed_once(database: Any) -> None:
    repo = ArtifactRepository(database)
    collection = database["roadmaps"]
    await collection.insert_one({"_id": "legacy", "_owner_id": "a", "n": 0})
    wins = await asyncio.gather(
        *(
            repo.replace_if(ArtifactKind.ROADMAP, "legacy", {"n": i}, owner_id="a", expected_rev=0)
            for i in range(4)
        )
    )
    assert wins.count(True) == 1


async def test_refresh_token_is_consumed_once(database: Any) -> None:
    store = MongoRefreshStore(database["refresh_tokens"])
    await store.initialize()
    now = datetime.now(UTC)
    await store.add(
        RefreshRecord(
            token_hash="h1", user_id="u", family_id="f", expires_at=now + timedelta(days=1)
        )
    )
    results = await asyncio.gather(*(store.consume("h1", now) for _ in range(6)))
    assert sum(r is not None for r in results) == 1


async def test_rate_limiter_counts_atomically(database: Any) -> None:
    limiter = MongoRateLimiter(database["rate_limits"])
    await limiter.initialize()
    decisions = await asyncio.gather(*(limiter.hit("b", "k", 5, 60) for _ in range(12)))
    assert sum(d.allowed for d in decisions) == 5
