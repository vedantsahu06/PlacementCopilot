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
    document_metadata,
    document_text,
    index_jobs,
    owner_key,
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

    def retrieve(self, query: JDQuery, *, owner: str = "public") -> RetrievalResult:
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


def _uploaded(jd_id: str, company: str, text: str):
    base = next(jd for jd in CORPUS if jd.role_family is RoleFamily.BACKEND)
    return base.model_copy(
        update={"id": jd_id, "company": company, "raw_text": text, "source": "uploaded"}
    )


def test_uploaded_jds_are_searchable_only_by_their_owner() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    sync_index(collection, CORPUS[:20], embedder)
    text = "Quantum ledger engineer building zebra-proof settlement rails in Rust."
    index_jobs(collection, [_uploaded("jdu_a", "Secret Co", text)], embedder,
               owner=owner_key("user_a"))  # fmt: skip
    retriever = ChromaJDRetriever(collection, embedder, CORPUS)
    query = JDQuery(text="quantum ledger zebra settlement rails", top_k=5)

    mine = retriever.retrieve(query, owner=owner_key("user_a"))
    found = next(r for r in mine.results if r.jd_id == "jdu_a")
    assert found.company == "Secret Co"  # resolved from index metadata
    assert found.required_skills and "zebra" in found.snippet

    theirs = retriever.retrieve(query, owner=owner_key("user_b"))
    anonymous = retriever.retrieve(query)
    assert "jdu_a" not in {r.jd_id for r in theirs.results}
    assert "jdu_a" not in {r.jd_id for r in anonymous.results}


def test_expired_live_postings_drop_out_and_reindexing_is_free() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    live = _uploaded("live_1", "Live Co", "Walrus telemetry pipelines for polar fleets.")
    live = live.model_copy(update={"source": "live"})
    assert index_jobs(collection, [live], embedder, owner="public", expires_ts=1) == 1
    retriever = ChromaJDRetriever(collection, embedder, CORPUS)
    result = retriever.retrieve(JDQuery(text="walrus telemetry polar fleets", top_k=3))
    assert "live_1" not in {r.jd_id for r in result.results}  # expired in 1970

    calls = embedder.document_calls
    assert index_jobs(collection, [live], embedder, owner="public") == 0  # unchanged text
    assert embedder.document_calls == calls
    result = retriever.retrieve(JDQuery(text="walrus telemetry polar fleets", top_k=5))
    # Expiry refreshed without re-embedding.
    assert "live_1" in {r.jd_id for r in result.results}


def test_identical_postings_are_indexed_and_returned_once() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    text = "Narwhal search infrastructure with Elasticsearch and Kotlin."
    first = _uploaded("live_a", "Narwhal Inc", text).model_copy(update={"source": "live"})
    second = first.model_copy(update={"id": "live_b"})
    assert index_jobs(collection, [first, second], embedder, owner="public") == 1
    assert index_jobs(collection, [second], embedder, owner="public") == 0
    assert collection.count() == 1


def test_corpus_sync_relabels_old_vectors_without_re_embedding() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    subset = list(CORPUS[:5])
    # Vectors as an older release wrote them: no source/owner/expiry labels.
    legacy = []
    for jd in subset:
        metadata = document_metadata(jd, document_text(jd))
        for key in ("source", "owner_key", "expires_ts", "metadata_version",
                    "required_skills", "preferred_skills"):  # fmt: skip
            metadata.pop(key)
        legacy.append(metadata)
    collection.upsert(
        ids=[jd.id for jd in subset],
        embeddings=embedder.embed_documents([document_text(jd) for jd in subset]),
        metadatas=legacy,
    )
    calls = embedder.document_calls
    report = sync_index(collection, subset, embedder)
    assert report.unchanged == 5 and embedder.document_calls == calls
    retriever = ChromaJDRetriever(collection, embedder, subset)
    assert retriever.retrieve(JDQuery(text=subset[0].role, top_k=3)).results


def test_corpus_sync_never_deletes_live_or_uploaded_vectors() -> None:
    collection = _collection()
    embedder = HashEmbedder()
    index_jobs(collection, [_uploaded("jdu_x", "X", "Owl routing.")], embedder,
               owner=owner_key("u"))  # fmt: skip
    report = sync_index(collection, CORPUS[:3], embedder)
    assert report.deleted == 0
    assert collection.get(ids=["jdu_x"])["ids"] == ["jdu_x"]
