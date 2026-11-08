import chromadb

from app.config import get_settings


def get_chroma_client() -> chromadb.api.ClientAPI:
    settings = get_settings()

    if not settings.has_chroma:
        raise RuntimeError("CHROMA_API_KEY, CHROMA_TENANT, and CHROMA_DATABASE must be configured")

    return chromadb.CloudClient(
        tenant=settings.chroma_tenant,
        database=settings.chroma_database,
        api_key=settings.chroma_api_key,
    )


def smoke_chroma() -> list[str]:
    """Verify Chroma Cloud credentials and return collection names."""

    client = get_chroma_client()
    return [collection.name for collection in client.list_collections()]
