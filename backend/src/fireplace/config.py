"""Settings read from the environment or a local .env file."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", populate_by_name=True
    )

    database_url: SecretStr | None = Field(None, alias="FIREPLACE_DATABASE_URL")
    runtime: Literal["sprites", "docker"] = Field("sprites", alias="FIREPLACE_RUNTIME")
    memory: Literal["pinecone", "pgvector"] = Field("pinecone", alias="FIREPLACE_MEMORY")
    sprites_token: SecretStr | None = Field(None, alias="SPRITES_TOKEN")
    pinecone_api_key: SecretStr | None = Field(None, alias="PINECONE_API_KEY")
    pinecone_index: str = Field("fireplace", alias="PINECONE_INDEX")
    oasdiff_path: str | None = Field(None, alias="OASDIFF_PATH")
    model_provider: Literal["anthropic", "openrouter"] = Field(
        "anthropic", alias="FIREPLACE_MODEL_PROVIDER"
    )
    anthropic_api_key: SecretStr | None = Field(None, alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field("claude-haiku-5-5", alias="ANTHROPIC_MODEL")
    run_budget_usd: float = Field(0.10, alias="FIREPLACE_RUN_BUDGET_USD")
    total_budget_usd: float = Field(1.00, alias="FIREPLACE_TOTAL_BUDGET_USD")
    openrouter_api_key: SecretStr | None = Field(None, alias="OPENROUTER_API_KEY")
    openrouter_model: str | None = Field(None, alias="OPENROUTER_MODEL")
    github_app_id: str | None = Field(None, alias="GITHUB_APP_ID")
    github_app_private_key_path: Path | None = Field(None, alias="GITHUB_APP_PRIVATE_KEY_PATH")
    github_webhook_secret: SecretStr | None = Field(None, alias="GITHUB_WEBHOOK_SECRET")
    sentry_dsn: SecretStr | None = Field(None, alias="SENTRY_DSN")
