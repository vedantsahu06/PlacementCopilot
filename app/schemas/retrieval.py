"""Job-description retrieval contracts."""

from enum import StrEnum

from pydantic import Field

from app.schemas.common import NonEmptyStr, RoleFamily, SchemaModel, Seniority, WorkMode


class RetrieverKind(StrEnum):
    SEMANTIC = "semantic"
    LEXICAL = "lexical"


class JDQuery(SchemaModel):
    """A retrieval request. Filters are exact metadata matches applied before ranking."""

    text: NonEmptyStr
    role_family: RoleFamily | None = None
    seniority: Seniority | None = None
    work_mode: WorkMode | None = None
    company: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class RetrievedJD(SchemaModel):
    """One retrieved posting with its identity and source preserved."""

    jd_id: NonEmptyStr
    company: NonEmptyStr
    role: NonEmptyStr
    role_family: RoleFamily
    seniority: Seniority
    work_mode: WorkMode
    location: str
    source_url: str
    score: float = Field(ge=0.0, le=1.0)
    retriever: RetrieverKind
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    snippet: str = ""


class RetrievalResult(SchemaModel):
    query: JDQuery
    retriever: RetrieverKind
    results: list[RetrievedJD] = Field(default_factory=list)
    fallback_reason: str | None = None


class IndexSyncReport(SchemaModel):
    collection: str
    total: int = Field(ge=0)
    added: int = Field(ge=0)
    updated: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    deleted: int = Field(ge=0)
    dry_run: bool = False
