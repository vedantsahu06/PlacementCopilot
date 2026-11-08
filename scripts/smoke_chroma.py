"""Verify Chroma Cloud credentials with a heartbeat and collection listing."""

from __future__ import annotations

import json
from typing import Any

from app.services.chroma import get_chroma_client


def run() -> dict[str, Any]:
    client = get_chroma_client()
    heartbeat = client.heartbeat()
    collections = sorted(collection.name for collection in client.list_collections())

    return {
        "status": "ok",
        "heartbeat": heartbeat,
        "collection_count": len(collections),
        "collections": collections,
    }


def main() -> None:
    print(json.dumps(run(), indent=2))


if __name__ == "__main__":
    main()
