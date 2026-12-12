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
* One collection holds three sources: the curated corpus, live postings fetched by job
  search, and JDs users uploaded. Each vector carries ``source`` and ``owner_key``
  metadata. Corpus and live postings are public; an uploaded JD is visible only to its
  owner, and every semantic query is filtered to ``public`` plus the caller's key.
  Live postings carry ``expires_ts`` and drop out of results when they expire.
* Retrieval only finds candidate postings. Skill matching, ATS scoring and ranking for
  a resume are separate steps (``app.intelligence.scoring``) that take the postings
  retrieval returns; retrieval never scores a resume.
"""

import hashlib
import logging
import re
import time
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
# Part of the content hash: bumping it re-embeds everything. Metadata-only changes use
# METADATA_VERSION instead, which relabels vectors without re-embedding them.
INDEX_SCHEMA_VERSION = "1"
METADATA_VERSION = 2
PUBLIC = "public"
NEVER_EXPIRES = 4_102_444_800  # 2100-01-01, for postings that do not expire


def owner_key(owner_id: str | None) -> str:
    """Index key for a JD owner. Anonymous uploads share one key, as everywhere else."""

    return f"u:{owner_id}" if owner_id is not None else "anon"


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class JDRetriever(Protocol):
    kind: RetrieverKind

    def retrieve(self, query: JDQuery, *, owner: str = PUBLIC) -> RetrievalResult: ...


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


def document_metadata(
    jd: JobDescription,
    text: str,
    *,
    owner: str = PUBLIC,
    expires_ts: int = NEVER_EXPIRES,
) -> dict[str, Any]:
    return {
        "source": jd.source,
        "owner_key": owner,
        "expires_ts": int(expires_ts),
        "required_skills": ",".join(jd.requirements.required_skills),
        "preferred_skills": ",".join(jd.requirements.preferred_skills),
        "metadata_version": METADATA_VERSION,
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

    def retrieve(self, query: JDQuery, *, owner: str = PUBLIC) -> RetrievalResult:
        # The lexical baseline covers the public curated corpus only.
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

    def retrieve(self, query: JDQuery, *, owner: str = PUBLIC) -> RetrievalResult:
        try:
            vector = self.embedder.embed_query(query.text)
            raw = self.collection.query(
                query_embeddings=[vector],
                # Over-fetch so de-duplication and stale IDs never shrink the result.
                n_results=min(query.top_k * 3, 60),
                where=scoped_where(query, owner, now_ts=int(time.time())),
                include=["metadatas", "distances", "documents"],
            )
        except Exception as exc:
            raise RetrievalError(f"semantic retrieval failed: {type(exc).__name__}") from exc

        ids = (raw.get("ids") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        results: list[RetrievedJD] = []
        seen_ids: set[str] = set()
        seen_postings: set[tuple[str, str, str]] = set()
        for index, (jd_id, distance) in enumerate(zip(ids, distances, strict=False)):
            if jd_id in seen_ids:
                continue
            seen_ids.add(jd_id)
            # Cosine distance is in [0, 2]; map to a [0, 1] similarity.
            score = 1.0 - float(distance) / 2.0
            jd = self.by_id.get(jd_id)
            item: RetrievedJD | None
            if jd is not None:
                item = to_retrieved(jd, score, self.kind)
            else:
                metadata = metadatas[index] if index < len(metadatas) else None
                document = documents[index] if index < len(documents) else ""
                item = _from_metadata(jd_id, metadata or {}, document or "", score, self.kind)
                if item is None:
                    logger.warning("retrieval.unresolvable_vector id=%s", jd_id)
                    continue
            # The same posting can arrive under two IDs (two job boards): keep the best.
            posting = (item.company.casefold(), item.role.casefold(), item.location.casefold())
            if posting in seen_postings:
                continue
            seen_postings.add(posting)
            results.append(item)
            if len(results) == query.top_k:
                break
        return RetrievalResult(query=query, retriever=self.kind, results=results)


def scoped_where(query: JDQuery, owner: str, *, now_ts: int) -> dict[str, Any]:
    """The query's filters, restricted to what ``owner`` may see and not expired."""

    clauses: list[dict[str, Any]] = [
        {"owner_key": {"$in": sorted({PUBLIC, owner})}},
        {"expires_ts": {"$gte": now_ts}},
    ]
    base = where_clause(query)
    if base is not None:
        clauses.extend(base["$and"] if "$and" in base else [base])
    return {"$and": clauses}


def _from_metadata(
    jd_id: str, metadata: dict[str, Any], document: str, score: float, kind: RetrieverKind
) -> RetrievedJD | None:
    try:
        return RetrievedJD(
            jd_id=jd_id,
            company=metadata["company"],
            role=metadata["role"],
            role_family=metadata["role_family"],
            seniority=metadata["seniority"],
            work_mode=metadata["work_mode"],
            location=metadata.get("location") or "Not specified",
            source_url=metadata.get("source_url") or "",
            score=round(max(0.0, min(1.0, score)), 4),
            retriever=kind,
            required_skills=_split_ids(metadata.get("required_skills")),
            preferred_skills=_split_ids(metadata.get("preferred_skills")),
            # The embedded document is a header plus the posting; show the posting.
            snippet=_snippet(document.split("\n", 3)[-1]),
        )
    except (KeyError, ValueError):
        return None


def _split_ids(value: Any) -> list[str]:
    return [item for item in str(value or "").split(",") if item]


class FallbackJDRetriever:
    """Semantic first; lexical when semantic fails or returns nothing."""

    def __init__(self, primary: JDRetriever | None, fallback: LexicalJDRetriever) -> None:
        self.primary = primary
        self.fallback = fallback
        self.kind = primary.kind if primary is not None else fallback.kind

    def retrieve(self, query: JDQuery, *, owner: str = PUBLIC) -> RetrievalResult:
        if self.primary is None:
            result = self.fallback.retrieve(query)
            return result.model_copy(update={"fallback_reason": "semantic index not configured"})
        try:
            result = self.primary.retrieve(query, owner=owner)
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
    existing_meta: dict[str, dict[str, Any]] = {}
    for jd_id, metadata in zip(
        existing.get("ids") or [], existing.get("metadatas") or [], strict=False
    ):
        metadata = metadata or {}
        # Only corpus vectors are synced here; live and uploaded JDs are indexed by
        # `index_jobs`. Vectors written before `source` existed are all corpus.
        if metadata.get("source", "corpus") == "corpus":
            existing_meta[jd_id] = metadata
    existing_hashes = {jd_id: meta.get("content_hash") for jd_id, meta in existing_meta.items()}

    pending: list[tuple[JobDescription, str, dict[str, Any]]] = []
    relabel: list[tuple[str, dict[str, Any]]] = []
    added = updated = unchanged = 0
    for jd in unique:
        text = document_text(jd, taxonomy)
        metadata = document_metadata(jd, text)
        previous = existing_hashes.get(jd.id)
        if previous == metadata["content_hash"]:
            unchanged += 1
            if existing_meta[jd.id].get("metadata_version") != METADATA_VERSION:
                relabel.append((jd.id, metadata))  # same text: new labels, no embedding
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
        if relabel:
            collection.update(
                ids=[jd_id for jd_id, _ in relabel],
                metadatas=[metadata for _, metadata in relabel],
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


def index_jobs(
    collection: Any,
    jobs: Sequence[JobDescription],
    embedder: Embedder,
    *,
    owner: str,
    expires_ts: int = NEVER_EXPIRES,
) -> int:
    """Index live or uploaded postings; returns how many were embedded.

    Unchanged postings are not re-embedded (their expiry is refreshed). A posting whose
    text is already indexed under another ID in the same scope is skipped, so the same
    JD from two sources, or uploaded twice, is stored once.
    """

    taxonomy = get_taxonomy()
    unique = list({jd.id: jd for jd in jobs}.values())
    if not unique:
        return 0
    prepared = []
    for jd in unique:
        text = document_text(jd, taxonomy)
        prepared.append((jd, text, document_metadata(jd, text, owner=owner, expires_ts=expires_ts)))

    existing = collection.get(ids=[jd.id for jd, _, _ in prepared], include=["metadatas"])
    current = {
        jd_id: (metadata or {}).get("content_hash")
        for jd_id, metadata in zip(
            existing.get("ids") or [], existing.get("metadatas") or [], strict=False
        )
    }
    refresh: list[tuple[str, dict[str, Any]]] = []
    pending: list[tuple[JobDescription, str, dict[str, Any]]] = []
    batch_hashes: set[str] = set()
    for jd, text, metadata in prepared:
        digest = metadata["content_hash"]
        if current.get(jd.id) == digest:
            refresh.append((jd.id, metadata))
            continue
        if digest in batch_hashes or _indexed_elsewhere(collection, digest, owner, jd.id):
            continue
        batch_hashes.add(digest)
        pending.append((jd, text, metadata))

    if refresh:
        collection.update(
            ids=[jd_id for jd_id, _ in refresh], metadatas=[metadata for _, metadata in refresh]
        )
    if pending:
        vectors = embedder.embed_documents([text for _, text, _ in pending])
        collection.upsert(
            ids=[jd.id for jd, _, _ in pending],
            embeddings=vectors,
            documents=[text for _, text, _ in pending],
            metadatas=[metadata for _, _, metadata in pending],
        )
    return len(pending)


def _indexed_elsewhere(collection: Any, digest: str, owner: str, jd_id: str) -> bool:
    found = collection.get(
        where={
            "$and": [
                {"content_hash": digest},
                {"owner_key": {"$in": sorted({PUBLIC, owner})}},
            ]
        },
        limit=2,
        include=[],
    )
    return any(other != jd_id for other in found.get("ids") or [])
