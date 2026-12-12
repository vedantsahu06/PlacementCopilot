import os
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings.

    Local development reads a root ``.env`` (see ``.env.example``). Render and Docker
    inject the same values as environment variables, which take precedence.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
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

    # required: every /api route except health, auth, and the public catalog needs a token.
    # optional: anonymous use allowed (local development and offline demos only).
    # Unset, it follows ENVIRONMENT: required in production, optional elsewhere. Production
    # refuses to start in optional mode unless ALLOW_ANONYMOUS_IN_PRODUCTION=true.
    auth_mode: Literal["optional", "required"] | None = None
    allow_anonymous_in_production: bool = False
    jwt_secret: str | None = None
    # Access tokens are short-lived; the refresh token (httpOnly cookie) renews them.
    jwt_ttl_minutes: int = Field(default=30, ge=5, le=60 * 24)
    refresh_ttl_days: int = Field(default=14, ge=1, le=90)
    # Secure cookies need HTTPS. Unset, they are secure in production only.
    cookie_secure: bool | None = None

    # Abuse and cost protection. Counted per signed-in user, else per client IP.
    rate_limit_enabled: bool = True
    api_requests_per_minute: int = Field(default=120, ge=1)
    # Requests to endpoints that call Gemini (copilot turn, career agents run, AI review,
    # roadmap, interview, rewrite, JD upload). One request may make several model calls;
    # the agents' own call limits bound that.
    llm_requests_per_hour: int = Field(default=40, ge=1)
    llm_requests_per_day: int = Field(default=200, ge=1)
    anonymous_llm_requests_per_hour: int = Field(default=10, ge=0)
    login_max_failures: int = Field(default=5, ge=1)
    login_lockout_minutes: int = Field(default=15, ge=1)
    registrations_per_ip_per_hour: int = Field(default=10, ge=1)
    # Hard cap on any request body (resume and JD uploads are 10 MB).
    max_request_bytes: int = Field(default=12 * 1024 * 1024, ge=1024)
    # Optional Gemini help for low-confidence resume parses: fills gaps only, with
    # values copied verbatim from the resume text. Off by default (costs quota).
    # Bearer token for GET /api/metrics. Unset: open in development, off in production.
    metrics_token: str | None = None
    parser_llm_fallback: bool = False
    parser_llm_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    # Index the JD corpus into Chroma at startup when the collection is empty.
    index_on_startup: bool = True

    cors_origins: str = "http://localhost:5173,http://localhost:8000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def effective_auth_mode(self) -> Literal["optional", "required"]:
        if self.auth_mode is not None:
            return self.auth_mode
        return "required" if self.is_production else "optional"

    @property
    def secure_cookies(self) -> bool:
        return self.is_production if self.cookie_secure is None else self.cookie_secure

    def production_problems(self) -> list[str]:
        """Configuration that must never reach production. Empty outside production."""

        if not self.is_production:
            return []
        problems: list[str] = []
        if not self.jwt_secret or len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be set to at least 32 characters")
        if self.effective_auth_mode != "required" and not self.allow_anonymous_in_production:
            problems.append(
                "AUTH_MODE=optional is not allowed in production "
                "(set AUTH_MODE=required, or ALLOW_ANONYMOUS_IN_PRODUCTION=true for a demo)"
            )
        if self.storage_mode != "mongo":
            problems.append("STORAGE_MODE must be 'mongo' in production (no in-memory fallback)")
        if not self.mongodb_uri:
            problems.append("MONGODB_URI must be set in production")
        if self.debug:
            problems.append("DEBUG must be false in production")
        return problems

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
