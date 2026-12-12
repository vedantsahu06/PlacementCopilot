import logging
import re
from typing import Any

from pymongo import AsyncMongoClient

from app.config import get_settings

logger = logging.getLogger(__name__)

_client: AsyncMongoClient | None = None


def get_client() -> AsyncMongoClient:
    global _client

    if _client is None:
        settings = get_settings()
        if not settings.mongodb_uri:
            raise RuntimeError("MONGODB_URI is not configured")
        _client = AsyncMongoClient(
            settings.mongodb_uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
        )
    return _client


def get_db() -> Any:
    settings = get_settings()
    return get_client()[settings.mongodb_db]


async def ping_mongo() -> bool:
    try:
        await get_client().get_database("admin").command("ping")
        return True
    except Exception as exc:
        # Logged (not swallowed) so a bad URI does not silently switch STORAGE_MODE=auto
        # to the in-memory store. Credentials are stripped from the message.
        message = re.sub(r"//[^@/\s]+@", "//***@", str(exc))[:300]
        logger.warning("MongoDB ping failed: %s: %s", type(exc).__name__, message)
        return False


async def close_mongo() -> None:
    global _client

    if _client is not None:
        await _client.close()
        _client = None
