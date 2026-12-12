"""Build the configured JD retriever and its Chroma collection."""

import asyncio
import logging
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from langchain_google_genai import GoogleGenerativeAIEmbeddings
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.intelligence.jd.retrieval import (
    NEVER_EXPIRES,
    ChromaJDRetriever,
    FallbackJDRetriever,
    LexicalJDRetriever,
    index_jobs,
)
from app.schemas.jd import JobDescription
from app.services import catalog
from app.services.chroma import get_chroma_client

logger = logging.getLogger(__name__)


def get_embedder(settings: Settings | None = None) -> GoogleGenerativeAIEmbeddings:
    settings = settings or get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("Embeddings need GEMINI_API_KEY")
    return GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        api_key=SecretStr(settings.gemini_api_key),
        output_dimensionality=settings.embedding_dimensions,
    )


def get_jd_collection(settings: Settings | None = None) -> Any:
    settings = settings or get_settings()
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=settings.chroma_collection,
        configuration={"hnsw": {"space": "cosine"}},
        metadata={"embedding_model": settings.gemini_embedding_model},
        # Embeddings are always computed by Gemini and passed explicitly.
        embedding_function=None,
    )


@lru_cache(maxsize=1)
def get_jd_retriever() -> FallbackJDRetriever:
    settings = get_settings()
    corpus = catalog.corpus_entries()
    lexical = LexicalJDRetriever(corpus)
    if settings.retrieval_mode == "lexical" or not (settings.has_chroma and settings.has_gemini):
        return FallbackJDRetriever(None, lexical)
    try:
        semantic = ChromaJDRetriever(get_jd_collection(settings), get_embedder(settings), corpus)
    except Exception:
        logger.exception("Semantic JD retrieval is unavailable; using lexical retrieval")
        return FallbackJDRetriever(None, lexical)
    return FallbackJDRetriever(semantic, lexical)


def semantic_enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return settings.retrieval_mode == "semantic" and settings.has_chroma and settings.has_gemini


async def index_postings(
    jobs: Sequence[JobDescription], *, owner: str, expires_ts: int = NEVER_EXPIRES
) -> int:
    """Add live or uploaded postings to the semantic index, off the event loop.

    Best effort: the postings are already stored in MongoDB, which stays the source of
    truth, so a failure here is logged and only means they are missing from semantic
    search (lexical fallback and direct lookups still work).
    """

    if not jobs or not semantic_enabled():
        return 0

    def run() -> int:
        return index_jobs(
            get_jd_collection(), jobs, get_embedder(), owner=owner, expires_ts=expires_ts
        )

    try:
        embedded = await asyncio.to_thread(run)
    except Exception:
        logger.exception("jd_index.add_failed count=%s", len(jobs))
        return 0
    logger.info("jd_index.added count=%s embedded=%s", len(jobs), embedded)
    return embedded
