"""Verify MongoDB Atlas connectivity and a write/read/delete round-trip."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.db.mongo import close_mongo, get_client, get_db


async def run() -> dict[str, Any]:
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is not configured")

    await get_client().get_database("admin").command("ping")

    collection = get_db()["_phase0_smoke"]
    document = {"kind": "phase0", "created_at": datetime.now(UTC)}
    inserted = await collection.insert_one(document)
    found = await collection.find_one({"_id": inserted.inserted_id})
    await collection.delete_one({"_id": inserted.inserted_id})
    await close_mongo()

    return {
        "status": "ok",
        "database": settings.mongodb_db,
        "roundtrip": found is not None,
    }


def main() -> None:
    import json

    print(json.dumps(asyncio.run(run()), indent=2, default=str))


if __name__ == "__main__":
    main()
