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
    sprites_token: SecretStr | None = Field(None, alias="SPRITES_TOKEN")
    pinecone_api_key: SecretStr | None = Field(None, alias="PINECONE_API_KEY")
    pinecone_index: str = Field("fireplace", alias="PINECONE_INDEX")
    oasdiff_path: str | None = Field(None, alias="OASDIFF_PATH")
    anthropic_api_key: SecretStr | None = Field(None, alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field("claude-haiku-5-5", alias="ANTHROPIC_MODEL")
    run_budget_usd: float = Field(0.10, alias="FIREPLACE_RUN_BUDGET_USD")
    total_budget_usd: float = Field(1.00, alias="FIREPLACE_TOTAL_BUDGET_USD")
    github: Literal["app", "connector"] | None = Field(None, alias="FIREPLACE_GITHUB")
    github_repositories: str = Field("", alias="FIREPLACE_GITHUB_REPOSITORIES")
    public_names: str = Field("", alias="FIREPLACE_PUBLIC_REPOSITORIES")
    github_app_id: str | None = Field(None, alias="GITHUB_APP_ID")
    github_app_private_key_path: Path | None = Field(None, alias="GITHUB_APP_PRIVATE_KEY_PATH")

    @property
    def public_repositories(self) -> set[str]:
        """Repositories whose code and runs anyone may see in the dashboard. None by default."""
        return {name.strip() for name in self.public_names.split(",") if name.strip()}

    @property
    def github_route(self) -> Literal["app", "connector"]:
        """A GitHub App is used when there is one, because it reaches less than a connector."""
        return self.github or ("app" if self.github_app_id else "connector")
