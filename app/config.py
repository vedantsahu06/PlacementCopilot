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

    chroma_api_key: str | None = None
    chroma_tenant: str | None = None
    chroma_database: str | None = None
    chroma_collection: str = "job_descriptions"

    langchain_tracing_v2: bool = False
    langchain_api_key: str | None = None
    langchain_project: str = "placement-copilot"

    cors_origins: str = "http://localhost:5173,http://localhost:8000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def has_mongo(self) -> bool:
        return bool(self.mongodb_uri)

    @property
    def has_chroma(self) -> bool:
        return bool(self.chroma_api_key and self.chroma_tenant and self.chroma_database)

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)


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
