"""Checks each configured service: `uv run python -m fireplace.check`. Never prints secrets."""

import asyncio
from collections.abc import Callable

import anthropic
import httpx
import psycopg
from pinecone import Pinecone
from pydantic import SecretStr

from fireplace.config import Settings
from fireplace.runtime.sprites import SpritesRuntime


class NotConfigured(Exception):
    pass


def _require(secret: SecretStr | None) -> str:
    if secret is None:
        raise NotConfigured
    return secret.get_secret_value()


def check_database(settings: Settings) -> str:
    with psycopg.connect(_require(settings.database_url), connect_timeout=10) as connection:
        row = connection.execute(
            "select current_setting('server_version'),"
            " (select count(*) from pg_tables where schemaname = 'public')"
        ).fetchone()
    assert row is not None
    return f"PostgreSQL {row[0]}, {row[1]} tables"


def check_pinecone(settings: Settings) -> str:
    names = [
        index.name for index in Pinecone(api_key=_require(settings.pinecone_api_key)).indexes.list()
    ]
    state = "exists" if settings.pinecone_index in names else "not created yet"
    return f"index '{settings.pinecone_index}' {state}"


def check_sprites(settings: Settings) -> str:
    async def count() -> int:
        async with SpritesRuntime(_require(settings.sprites_token)) as runtime:
            return len(await runtime.names())

    return f"token accepted, {asyncio.run(count())} existing"


def check_model(settings: Settings) -> str:
    """Sends one very short request, so an empty balance is caught as well as a bad key."""
    if settings.model_provider == "openrouter":
        response = httpx.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {_require(settings.openrouter_api_key)}"},
        )
        response.raise_for_status()
        return "OpenRouter key accepted"
    client = anthropic.Anthropic(api_key=_require(settings.anthropic_api_key), timeout=30)
    message = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=256,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": "Reply with OK."}],
    )
    usage = message.usage
    return f"{message.model} replied ({usage.input_tokens} in, {usage.output_tokens} out)"


CHECKS: dict[str, Callable[[Settings], str]] = {
    "database": check_database,
    "pinecone": check_pinecone,
    "sprites": check_sprites,
    "model": check_model,
}


def describe(error: Exception) -> str:
    """Names the failure without its message, which can contain connection details."""
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    return type(error).__name__ + (f" (HTTP {status})" if status else "")


def main() -> int:
    settings = Settings()
    failed = False
    for name, check in CHECKS.items():
        try:
            print(f"ok    {name}: {check(settings)}")
        except NotConfigured:
            print(f"skip  {name}: not configured")
        except Exception as error:
            failed = True
            print(f"FAIL  {name}: {describe(error)}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
