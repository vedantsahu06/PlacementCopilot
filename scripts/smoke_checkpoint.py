"""Verify MongoDB LangGraph checkpoints (interrupt/resume) and long-term store."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.store.mongodb import MongoDBStore

from app.config import get_settings
from app.graph.checkpoint_spike import run_spike


def run() -> dict[str, Any]:
    settings = get_settings()
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is not configured")

    thread_id = f"phase0-{uuid4().hex[:10]}"

    with MongoDBSaver.from_conn_string(
        settings.mongodb_uri,
        settings.mongodb_db,
        ttl=60 * 60 * 24,
    ) as saver:
        spike = run_spike(saver, thread_id=thread_id)

    namespace = ("phase0", "smoke")
    with MongoDBStore.from_conn_string(
        conn_string=settings.mongodb_uri,
        db_name=settings.mongodb_db,
    ) as store:
        store.put(namespace, thread_id, {"status": "ok", "thread_id": thread_id})
        item = store.get(namespace, thread_id)
        store.delete(namespace, thread_id)

    if item is None:
        raise RuntimeError("MongoDBStore did not return the value it stored")

    return {
        "status": "ok",
        "checkpoint": spike,
        "store_roundtrip": item.value,
    }


def main() -> None:
    print(json.dumps(run(), indent=2, default=str))


if __name__ == "__main__":
    main()
