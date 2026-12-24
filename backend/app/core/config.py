"""Application settings, loaded once from the environment.

Nothing in ECHO hardcodes a model name, a dimension or a secret: those values
live here, come from the environment, and are read by every other module.
"""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The only environment names ECHO recognises. Anything else is a configuration
# mistake that would otherwise silently behave like development.
ENVIRONMENTS = ("development", "test", "production")
ENV_ALIASES = {"dev": "development", "prod": "production"}


class Settings(BaseSettings):
    """Runtime configuration for the ECHO backend."""

    model_config = SettingsConfigDict(
        env_prefix="ECHO_",
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # application
    env: str = "development"
    debug: bool = False
    secret_key: str = "dev-only-change-me"  # noqa: S105 - rejected when env=production
    access_token_minutes: int = 30
    refresh_token_days: int = 30
    allowed_origins: str = "http://localhost:5173"
    api_prefix: str = "/api/v1"

    # database
    database_url: str = "postgresql+psycopg://echo:echo@localhost:5432/echo"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # redis
    redis_url: str = "redis://localhost:6379/0"

    # ai providers
    ai_provider: str = "ollama"
    openai_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    # Local-first: nomic-embed-text returns 768-dimensional vectors, which is what
    # the memories.embedding column holds. OpenAI's 1536 would need a migration.
    embedding_dimensions: int = 768
    llm_timeout_seconds: int = 60
    # Local Ollama: no API key, no paid requests.
    ollama_base_url: str = "http://localhost:11434"
    ollama_extraction_model: str = "qwen3.5:4b"
    ollama_embedding_model: str = "nomic-embed-text:latest"

    # memory engine
    memory_retrieval_limit: int = 5
    memory_min_confidence: float = 0.35
    memory_min_importance: float = 0.25
    memory_dedup_threshold: float = 0.92
    memory_retention_days: int = 730

    # data export
    # Archives are private files on the API host, never under a static directory.
    export_storage_dir: str = "var/exports"
    # How long a finished archive stays downloadable. No duration is specified in
    # the product spec, so this is a conservative default awaiting confirmation.
    export_expiry_days: int = 7

    @field_validator("env", mode="before")
    @classmethod
    def _normalise_env(cls, value):
        """Accept one spelling per environment, whatever case it arrives in."""
        text = "development" if value is None else str(value).strip().lower()
        text = ENV_ALIASES.get(text, text)
        if text not in ENVIRONMENTS:
            raise ValueError(f"ECHO_ENV must be one of: {', '.join(ENVIRONMENTS)}")
        return text

    @field_validator("debug")
    @classmethod
    def _reject_debug_in_production(cls, value: bool, info):
        """Debug is a development tool; production must never turn it on."""
        env = (info.data or {}).get("env", "development")
        if env == "production" and value:
            raise ValueError("ECHO_DEBUG must be false in production")
        return value

    @field_validator("secret_key")
    @classmethod
    def _reject_default_secret_in_production(cls, value: str, info):
        env = (info.data or {}).get("env", "development")
        if env == "production" and value in ("dev-only-change-me", ""):
            raise ValueError("ECHO_SECRET_KEY must be set in production")
        return value

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def database_url_safe(self) -> str:
        """Database URL with the password masked, for logs."""
        if "@" not in self.database_url:
            return self.database_url
        scheme, rest = self.database_url.split("://", 1)
        credentials, host = rest.split("@", 1)
        user = credentials.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}"


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance."""
    return Settings()


settings = get_settings()
