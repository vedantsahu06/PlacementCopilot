"""JD retrieval: lexical ranking, filters, Chroma sync and fallback. No network."""

import hashlib
from uuid import uuid4

import chromadb
import pytest

from app.intelligence.jd.retrieval import (
    ChromaJDRetriever,
    FallbackJDRetriever,
    LexicalJDRetriever,
    RetrievalError,
    sync_index,
    where_clause,
)
from app.schemas.common import RoleFamily, Seniority
from app.schemas.retrieval import JDQuery, RetrievalResult, RetrieverKind
from app.services import catalog

CORPUS = catalog.corpus_entries()


class HashEmbedder:
    """Deterministic bag-of-words embedding: similar texts share dimensions."""

    dims = 64

    def __init__(self) -> None:
        self.document_calls = 0

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dims
        for token in text.casefold().split():
            bucket = int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dims
            vector[bucket] += 1.0
        return vector

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_calls += len(texts)
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def _collection():
    client = chromadb.EphemeralClient()
    return client.create_collection(
        f"test_{uuid4().hex[:12]}",
        configuration={"hnsw": {"space": "cosine"}},
        embedding_function=None,
    )


def test_lexical_retrieval_respects_filters_and_top_k() -> None:
    retriever = LexicalJDRetriever(CORPUS)
    result = retriever.retrieve(
        JDQuery(
            text="python postgresql docker",
            role_family=RoleFamily.BACKEND,
            seniority=Seniority.MID,
            top_k=3,
        )
    )
    assert result.retriever is RetrieverKind.LEXICAL
    assert 0 < len(result.results) <= 3
    assert all(jd.role_family is RoleFamily.BACKEND for jd in result.results)
    assert all(jd.seniority is Seniority.MID for jd in result.results)
    assert [jd.score for jd in result.results] == sorted(
        (jd.score for jd in result.results), reverse=True
    )


def test_lexical_retrieval_is_deterministic_and_unique() -> None:
    retriever = LexicalJDRetriever(CORPUS)
    query = JDQuery(text="kubernetes terraform aws", top_k=10)
    first = retriever.retrieve(query)
    second = retriever.retrieve(query)
    ids = [jd.jd_id for jd in first.results]
    assert ids == [jd.jd_id for jd in second.results]
    assert len(ids) == len(set(ids))


def test_where_clause_combines_filters() -> None:
    assert where_clause(JDQuery(text="x")) is None
    assert where_clause(JDQuery(text="x", role_family=RoleFamily.MOBILE)) == {
        "role_family": "mobile"
    }
    combined = where_clause(JDQuery(text="x", role_family=RoleFamily.MOBILE, company=" Acme "))
    assert combined == {"$and": [{"role_family": "mobile"}, {"company_key": "acme"}]}


def test_sync_index_embeds_only_changes_and_deletes_stale_ids() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    subset = list(CORPUS[:10])

    first = sync_index(collection, subset, embedder)
    assert (first.added, first.unchanged, first.deleted) == (10, 0, 0)
    assert embedder.document_calls == 10

    second = sync_index(collection, subset, embedder)
    assert (second.added, second.updated, second.unchanged) == (0, 0, 10)
    assert embedder.document_calls == 10  # nothing re-embedded

    changed = subset[0].model_copy(update={"raw_text": subset[0].raw_text + " Updated."})
    third = sync_index(collection, [changed, *subset[1:8]], embedder)
    assert (third.updated, third.unchanged, third.deleted) == (1, 7, 2)
    assert collection.count() == 8


def test_semantic_retrieval_returns_sources_and_respects_filters() -> None:
    collection = _collection()
    sync_index(collection, CORPUS, HashEmbedder())
    retriever = ChromaJDRetriever(collection, HashEmbedder(), CORPUS)

    result = retriever.retrieve(
        JDQuery(text="react typescript", role_family=RoleFamily.FRONTEND, top_k=4)
    )
    assert result.retriever is RetrieverKind.SEMANTIC
    assert len(result.results) == 4
    assert all(jd.role_family is RoleFamily.FRONTEND for jd in result.results)
    assert all(jd.source_url.startswith("http") for jd in result.results)
    assert all(0.0 <= jd.score <= 1.0 for jd in result.results)


class _FailingRetriever:
    kind = RetrieverKind.SEMANTIC

    def retrieve(self, query: JDQuery) -> RetrievalResult:
        raise RetrievalError("semantic retrieval failed: ConnectionError")


def test_fallback_uses_lexical_when_semantic_fails() -> None:
    retriever = FallbackJDRetriever(_FailingRetriever(), LexicalJDRetriever(CORPUS))
    result = retriever.retrieve(JDQuery(text="selenium test automation", top_k=3))
    assert result.retriever is RetrieverKind.LEXICAL
    assert result.fallback_reason is not None and "ConnectionError" in result.fallback_reason
    assert result.results


def test_query_validation() -> None:
    with pytest.raises(ValueError):
        JDQuery(text="", top_k=3)
    with pytest.raises(ValueError):
        JDQuery(text="x", top_k=50)
