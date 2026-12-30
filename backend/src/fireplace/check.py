"""Checks each configured service: `uv run python -m fireplace.check`. Never prints secrets."""

import asyncio
import re
from collections.abc import Callable

import psycopg

from fireplace.config import Settings
from fireplace.runtime.sprites import SpritesRuntime
from fireplace.services import NotConfigured, Services, require


def check_database(settings: Settings) -> str:
    with psycopg.connect(require(settings.database_url), connect_timeout=10) as connection:
        row = connection.execute(
            "select current_setting('server_version'),"
            " (select count(*) from pg_tables where schemaname = 'public')"
        ).fetchone()
    assert row is not None
    return f"PostgreSQL {row[0]}, {row[1]} tables"


def check_pinecone(settings: Settings) -> str:
    services = Services(settings)
    state = "exists" if services.index_exists() else "not created yet"
    return f"index '{settings.pinecone_index}' {state} (by {services.route('pinecone')})"


def check_sprites(settings: Settings) -> str:
    async def count() -> int:
        async with SpritesRuntime(require(settings.sprites_token)) as runtime:
            return len(await runtime.names())

    return f"token accepted, {asyncio.run(count())} existing"


def check_github(settings: Settings) -> str:
    app = Services(settings).github()
    names = [repository["full_name"] for repository in app.repositories()]
    for name in names:
        app.token_for(name)  # fails if a needed permission is missing
    return (
        "can open pull requests in "
        + (", ".join(names) or "no repositories yet")
        + (f" (by {settings.github_route})")
    )


def check_model(settings: Settings) -> str:
    """Sends one very short request, so an empty balance is caught as well as a bad key."""
    services = Services(settings)
    message = services.claude(timeout=30).messages.create(
        model=settings.anthropic_model,
        max_tokens=256,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": "Reply with OK."}],
    )
    usage = message.usage
    counts = f"{usage.input_tokens} in, {usage.output_tokens} out"
    return f"{message.model} replied ({counts}, by {services.route('anthropic')})"


CHECKS: dict[str, Callable[[Settings], str]] = {
    "database": check_database,
    "pinecone": check_pinecone,
    "sprites": check_sprites,
    "github": check_github,
    "model": check_model,
}


def _connector(path: str) -> str:
    found = re.match(r"/v1/gateway/(\w+)/", path)
    return f", {found[1]} connector" if found else ""


def describe(error: BaseException) -> str:
    """Names the failure without its message, which can contain connection details."""
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    if response := getattr(error, "response", None):
        status = status or getattr(response, "status_code", None)
        # The host only, because a path or query can hold private details.
        request = getattr(response, "request", None)
        host = f" from {request.url.host}{_connector(request.url.path)}" if request else ""
        return f"{type(error).__name__} (HTTP {status}{host})"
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
