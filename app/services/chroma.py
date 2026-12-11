"""ChromaDB client.

``local`` (default) uses an on-disk PersistentClient; mount ``CHROMA_PATH`` as a
volume in Docker. ``cloud`` uses Chroma Cloud, which stopped accepting writes on
2026-12-07 and serves reads only until 2026-12-22, so it is kept for read-only
migration and should not be used for new deployments.
"""

from pathlib import Path

import chromadb

from app.config import get_settings


def get_chroma_client() -> chromadb.api.ClientAPI:
    settings = get_settings()

    if settings.chroma_mode == "local":
        path = Path(settings.chroma_path)
        path.mkdir(parents=True, exist_ok=True)
        return chromadb.PersistentClient(path=str(path))

    if not settings.has_chroma_cloud:
        raise RuntimeError("CHROMA_API_KEY, CHROMA_TENANT, and CHROMA_DATABASE must be configured")
    return chromadb.CloudClient(
        tenant=settings.chroma_tenant,
        database=settings.chroma_database,
        api_key=settings.chroma_api_key,
    )


def smoke_chroma() -> list[str]:
    """Verify the configured Chroma client and return collection names."""

    client = get_chroma_client()
    return [collection.name for collection in client.list_collections()]
