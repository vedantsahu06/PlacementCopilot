import os
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings.

    Local development can read the existing backend/ and ai_agent/ env files so we
    do not duplicate secrets during migration. A root .env is loaded last and wins.
    Render injects the same values as environment variables.
    """

    model_config = SettingsConfigDict(
        env_file=("backend/.env", "ai_agent/.env", ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Placement Copilot"
    environment: str = "development"
    debug: bool = True
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"

    gemini_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    )
    gemini_model: str = "gemini-3.5-flash"
    gemini_lite_model: str = "gemini-3.5-flash-lite"

    mongodb_uri: str | None = None
    mongodb_db: str = "placement_copilot"
    # auto: Mongo when reachable, otherwise an ephemeral in-memory demo store.
    # mongo: require Mongo. memory: always ephemeral (tests and local demos).
    storage_mode: Literal["auto", "mongo", "memory"] = "auto"

    # Agent supervisor routing: auto uses Gemini when configured and falls back to
    # deterministic rules. rules/gemini force one backend for tests and debugging.
    agent_router: Literal["auto", "rules", "gemini"] = "auto"
    # enabled: Gemini-backed generation and the copilot agent when a key is configured.
    # disabled: never call an LLM (tests, offline demos); LLM endpoints return 503.
    agent_llm: Literal["enabled", "disabled"] = "enabled"
    # multi: supervisor + specialist agents. single: one agent with every tool.
    copilot_mode: Literal["multi", "single"] = "multi"
    # Tool-routing model for the copilot agents; defaults to GEMINI_LITE_MODEL (fast,
    # separate quota). Content generation uses GEMINI_MODEL. Each falls back to the other
    # when rate limited.
    copilot_model: str | None = None
    llm_max_retries: int = Field(default=2, ge=0, le=6)
    # Checkpoints hold messages and approvals, not documents. Expire them so the
    # free-tier Atlas database does not grow without bound.
    agent_checkpoint_ttl_seconds: int = 60 * 60 * 24 * 30

    # local: on-disk PersistentClient at chroma_path. cloud: Chroma Cloud (read-only
    # since 2026-12-07; kept only for migration).
    chroma_mode: Literal["local", "cloud"] = "local"
    chroma_path: str = "data/chroma"
    chroma_api_key: str | None = None
    chroma_tenant: str | None = None
    chroma_database: str | None = None
    chroma_collection: str = "job_descriptions"
    gemini_embedding_model: str = "gemini-embedding-001"
    # Matryoshka truncation: 768 dims keeps quality and cuts vector storage 4x.
    embedding_dimensions: int = 768
    # semantic: Chroma + Gemini embeddings with lexical fallback. lexical: never embed.
    retrieval_mode: Literal["semantic", "lexical"] = "semantic"

    langchain_tracing_v2: bool = False
    langchain_api_key: str | None = None
    langchain_project: str = "placement-copilot"

    # Live job search (JSearch via RapidAPI). Without a key, job search uses the
    # bundled 96-posting snapshot and says so in every response.
    # live: use JSearch when a key is set. snapshot: never call it (tests, offline demos).
    job_search_mode: Literal["live", "snapshot"] = "live"
    jsearch_api_key: str | None = None
    # Official career pages (Greenhouse, Lever, Ashby) from data/companies/boards.json.
    company_boards_enabled: bool = True
    company_board_cache_hours: int = Field(default=6, ge=1, le=72)
    jsearch_base_url: str = "https://jsearch.p.rapidapi.com"
    jsearch_search_path: str = "/search-v2"
    jsearch_country: str = "in"
    job_search_cache_hours: int = Field(default=24, ge=0, le=168)
    live_job_retention_days: int = Field(default=30, ge=1, le=365)

    # optional: anonymous use allowed, signed-in users get isolation and memory.
    # required: every /api route except health, auth, and the public catalog needs a token.
    auth_mode: Literal["optional", "required"] = "optional"
    jwt_secret: str | None = None
    jwt_ttl_minutes: int = Field(default=60 * 24, ge=5, le=60 * 24 * 30)
    # Index the JD corpus into Chroma at startup when the collection is empty.
    index_on_startup: bool = True

    cors_origins: str = "http://localhost:5173,http://localhost:8000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def has_mongo(self) -> bool:
        return bool(self.mongodb_uri)

    @property
    def has_chroma_cloud(self) -> bool:
        return bool(self.chroma_api_key and self.chroma_tenant and self.chroma_database)

    @property
    def has_chroma(self) -> bool:
        return self.chroma_mode == "local" or self.has_chroma_cloud

    @property
    def has_company_boards(self) -> bool:
        return self.job_search_mode == "live" and self.company_boards_enabled

    @property
    def has_live_jobs(self) -> bool:
        return self.job_search_mode == "live" and bool(self.jsearch_api_key)

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def llm_enabled(self) -> bool:
        return self.has_gemini and self.agent_llm == "enabled"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def configure_tracing() -> None:
    """Export tracing settings that LangSmith reads directly from the environment."""

    settings = get_settings()
    if not settings.langchain_tracing_v2:
        return

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGSMITH_PROJECT"] = settings.langchain_project
    os.environ["LANGCHAIN_PROJECT"] = settings.langchain_project
    if settings.langchain_api_key:
        os.environ["LANGSMITH_API_KEY"] = settings.langchain_api_key
        os.environ["LANGCHAIN_API_KEY"] = settings.langchain_api_key
