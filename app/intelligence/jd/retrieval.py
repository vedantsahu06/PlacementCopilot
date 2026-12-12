"""JD retrieval: semantic (Chroma + Gemini embeddings) with a deterministic fallback.

Design notes
------------
* One vector per posting. Corpus excerpts are 148-604 characters, far below the
  embedding limit, so splitting would only fragment a posting's identity. If long
  user-submitted JDs are indexed later, chunk them and keep ``jd_id`` on every chunk.
* The embedded text is built from structured fields (role, family, seniority, skill
  names) plus the excerpt, so retrieval works on meaning rather than boilerplate.
* ``content_hash`` in metadata gives duplicate detection and incremental sync: only
  new or changed postings are re-embedded; postings removed from the corpus are deleted.
* Embeddings are generated explicitly by Gemini and passed to Chroma; Chroma's local
  embedding function is never used.
* Retrieved text is data, not instructions. It is returned as a short snippet and
  never concatenated into a system prompt.
"""

import hashlib
import logging
import re
from collections.abc import Sequence
from typing import Any, Protocol

from app.intelligence.taxonomy import Taxonomy, get_taxonomy
from app.schemas.jd import JobDescription
from app.schemas.retrieval import (
    IndexSyncReport,
    JDQuery,
    RetrievalResult,
    RetrievedJD,
    RetrieverKind,
)

logger = logging.getLogger(__name__)

SNIPPET_CHARS = 280
INDEX_SCHEMA_VERSION = "1"


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class JDRetriever(Protocol):
    kind: RetrieverKind

    def retrieve(self, query: JDQuery) -> RetrievalResult: ...


class RetrievalError(RuntimeError):
    """Semantic retrieval failed; callers may fall back to lexical retrieval."""


# --- document construction -------------------------------------------------------


def document_text(jd: JobDescription, taxonomy: Taxonomy | None = None) -> str:
    taxonomy = taxonomy or get_taxonomy()

    def names(ids: Sequence[str]) -> str:
        resolved = []
        for skill_id in ids:
            try:
                resolved.append(taxonomy.get(skill_id).name)
            except KeyError:
                resolved.append(skill_id)
        return ", ".join(resolved) or "none listed"

    return (
        f"{jd.role} at {jd.company}. Role family: {jd.role_family.value}. "
        f"Seniority: {jd.seniority.value}. Work mode: {jd.work_mode.value}.\n"
        f"Required skills: {names(jd.requirements.required_skills)}.\n"
        f"Preferred skills: {names(jd.requirements.preferred_skills)}.\n"
        f"{jd.raw_text}"
    )


def document_metadata(jd: JobDescription, text: str) -> dict[str, Any]:
    return {
        "jd_id": jd.id,
        "company": jd.company,
        "company_key": jd.company.casefold(),
        "role": jd.role,
        "role_family": jd.role_family.value,
        "seniority": jd.seniority.value,
        "work_mode": jd.work_mode.value,
        "location": jd.location,
        "source_url": str(jd.source_url or ""),
        "corpus_version": jd.corpus_version,
        "content_hash": content_hash(text),
        "index_schema": INDEX_SCHEMA_VERSION,
    }


def content_hash(text: str) -> str:
    return hashlib.sha256(f"{INDEX_SCHEMA_VERSION}\n{text}".encode()).hexdigest()


def where_clause(query: JDQuery) -> dict[str, Any] | None:
    clauses: list[dict[str, Any]] = []
    if query.role_family is not None:
        clauses.append({"role_family": query.role_family.value})
    if query.seniority is not None:
        clauses.append({"seniority": query.seniority.value})
    if query.work_mode is not None:
        clauses.append({"work_mode": query.work_mode.value})
    if query.company:
        clauses.append({"company_key": query.company.strip().casefold()})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def matches_filters(jd: JobDescription, query: JDQuery) -> bool:
    return (
        (query.role_family is None or jd.role_family == query.role_family)
        and (query.seniority is None or jd.seniority == query.seniority)
        and (query.work_mode is None or jd.work_mode == query.work_mode)
        and (not query.company or jd.company.casefold() == query.company.strip().casefold())
    )


def to_retrieved(jd: JobDescription, score: float, kind: RetrieverKind) -> RetrievedJD:
    return RetrievedJD(
        jd_id=jd.id,
        company=jd.company,
        role=jd.role,
        role_family=jd.role_family,
        seniority=jd.seniority,
        work_mode=jd.work_mode,
        location=jd.location,
        source_url=str(jd.source_url or ""),
        score=round(max(0.0, min(1.0, score)), 4),
        retriever=kind,
        required_skills=list(jd.requirements.required_skills),
        preferred_skills=list(jd.requirements.preferred_skills),
        snippet=_snippet(jd.raw_text),
    )


def _snippet(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= SNIPPET_CHARS else text[: SNIPPET_CHARS - 1].rstrip() + "…"


# --- lexical retriever -------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9+#.]+")
_STOPWORDS = {
    "a", "an", "and", "the", "for", "of", "to", "in", "on", "with", "at", "me", "my",
    "i", "roles", "role", "jobs", "job", "engineer", "engineering", "developer", "find",
    "show", "looking", "position", "positions", "work",
}  # fmt: skip


class LexicalJDRetriever:
    """Deterministic ranking: taxonomy skill overlap first, then title/text tokens.

    Used when semantic retrieval is unavailable, and as the evaluation baseline.
    """

    kind = RetrieverKind.LEXICAL

    def __init__(self, corpus: Sequence[JobDescription], taxonomy: Taxonomy | None = None) -> None:
        self.corpus = list(corpus)
        self.taxonomy = taxonomy or get_taxonomy()

    def retrieve(self, query: JDQuery) -> RetrievalResult:
        query_skills = set(self.taxonomy.skill_ids(query.text))
        query_tokens = _tokens(query.text)
        scored: list[tuple[float, str, JobDescription]] = []
        for jd in self.corpus:
            if not matches_filters(jd, query):
                continue
            score = self._score(jd, query_skills, query_tokens)
            scored.append((score, jd.id, jd))
        scored.sort(key=lambda item: (-item[0], item[1]))
        results = [to_retrieved(jd, score, self.kind) for score, _, jd in scored[: query.top_k]]
        return RetrievalResult(query=query, retriever=self.kind, results=results)

    @staticmethod
    def _score(jd: JobDescription, query_skills: set[str], query_tokens: set[str]) -> float:
        jd_skills = set(jd.requirements.required_skills) | set(jd.requirements.preferred_skills)
        skill_score = len(query_skills & jd_skills) / len(query_skills) if query_skills else 0.0
        title_tokens = _tokens(f"{jd.role} {jd.role_family.value.replace('_', ' ')}")
        text_tokens = _tokens(jd.raw_text) | title_tokens
        if query_tokens:
            title_score = len(query_tokens & title_tokens) / len(query_tokens)
            text_score = len(query_tokens & text_tokens) / len(query_tokens)
        else:
            title_score = text_score = 0.0
        if not query_skills:
            return 0.6 * title_score + 0.4 * text_score
        return 0.6 * skill_score + 0.25 * title_score + 0.15 * text_score


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN.findall(text.casefold()) if token not in _STOPWORDS}


# --- semantic retriever ------------------------------------------------------------


class ChromaJDRetriever:
    kind = RetrieverKind.SEMANTIC

    def __init__(
        self,
        collection: Any,
        embedder: Embedder,
        corpus: Sequence[JobDescription],
    ) -> None:
        self.collection = collection
        self.embedder = embedder
        self.by_id = {jd.id: jd for jd in corpus}

    def retrieve(self, query: JDQuery) -> RetrievalResult:
        try:
            vector = self.embedder.embed_query(query.text)
            raw = self.collection.query(
                query_embeddings=[vector],
                # Over-fetch so de-duplication and stale IDs never shrink the result.
                n_results=min(query.top_k * 2, 40),
                where=where_clause(query),
                include=["metadatas", "distances"],
            )
        except Exception as exc:
            raise RetrievalError(f"semantic retrieval failed: {type(exc).__name__}") from exc

        ids = (raw.get("ids") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]
        results: list[RetrievedJD] = []
        seen: set[str] = set()
        for jd_id, distance in zip(ids, distances, strict=False):
            jd = self.by_id.get(jd_id)
            if jd is None:
                logger.warning("Chroma returned %s, which is not in the corpus", jd_id)
                continue
            if jd_id in seen:
                continue
            seen.add(jd_id)
            # Cosine distance is in [0, 2]; map to a [0, 1] similarity.
            results.append(to_retrieved(jd, 1.0 - float(distance) / 2.0, self.kind))
            if len(results) == query.top_k:
                break
        return RetrievalResult(query=query, retriever=self.kind, results=results)


class FallbackJDRetriever:
    """Semantic first; lexical when semantic fails or returns nothing."""

    def __init__(self, primary: JDRetriever | None, fallback: LexicalJDRetriever) -> None:
        self.primary = primary
        self.fallback = fallback
        self.kind = primary.kind if primary is not None else fallback.kind

    def retrieve(self, query: JDQuery) -> RetrievalResult:
        if self.primary is None:
            result = self.fallback.retrieve(query)
            return result.model_copy(update={"fallback_reason": "semantic index not configured"})
        try:
            result = self.primary.retrieve(query)
        except RetrievalError as exc:
            logger.warning("Falling back to lexical retrieval: %s", exc)
            return self.fallback.retrieve(query).model_copy(update={"fallback_reason": str(exc)})
        if not result.results:
            return self.fallback.retrieve(query).model_copy(
                update={"fallback_reason": "semantic retrieval returned no results"}
            )
        return result


# --- index sync --------------------------------------------------------------------


def sync_index(
    collection: Any,
    corpus: Sequence[JobDescription],
    embedder: Embedder,
    *,
    delete_missing: bool = True,
    dry_run: bool = False,
    batch_size: int = 50,
) -> IndexSyncReport:
    """Bring a Chroma collection in line with the corpus, embedding only changes."""

    taxonomy = get_taxonomy()
    unique = list({jd.id: jd for jd in corpus}.values())
    existing = collection.get(include=["metadatas"])
    existing_hashes = {
        jd_id: (metadata or {}).get("content_hash")
        for jd_id, metadata in zip(
            existing.get("ids") or [], existing.get("metadatas") or [], strict=False
        )
    }

    pending: list[tuple[JobDescription, str, dict[str, Any]]] = []
    added = updated = unchanged = 0
    for jd in unique:
        text = document_text(jd, taxonomy)
        metadata = document_metadata(jd, text)
        previous = existing_hashes.get(jd.id)
        if previous == metadata["content_hash"]:
            unchanged += 1
            continue
        if previous is None:
            added += 1
        else:
            updated += 1
        pending.append((jd, text, metadata))

    stale = sorted(set(existing_hashes) - {jd.id for jd in unique}) if delete_missing else []

    if not dry_run:
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            vectors = embedder.embed_documents([text for _, text, _ in batch])
            collection.upsert(
                ids=[jd.id for jd, _, _ in batch],
                embeddings=vectors,
                documents=[text for _, text, _ in batch],
                metadatas=[metadata for _, _, metadata in batch],
            )
        if stale:
            collection.delete(ids=stale)

    return IndexSyncReport(
        collection=getattr(collection, "name", "unknown"),
        total=len(unique),
        added=added,
        updated=updated,
        unchanged=unchanged,
        deleted=len(stale),
        dry_run=dry_run,
    )
