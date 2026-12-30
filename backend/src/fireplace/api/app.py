"""What the dashboard reads. It has no login, so it only shows repositories listed as public.

uv run uvicorn fireplace.api.app:app
"""

from collections.abc import Iterator
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, HTTPException

from fireplace.config import Settings
from fireplace.graph import store

app = FastAPI(title="Fireplace")


def get_settings() -> Settings:
    return Settings()


Configured = Annotated[Settings, Depends(get_settings)]


def get_connection(settings: Configured) -> Iterator[psycopg.Connection[Any]]:
    if settings.database_url is None:
        raise HTTPException(503, "the database is not configured")
    url = settings.database_url.get_secret_value()
    try:
        connection = psycopg.connect(url, connect_timeout=5)
    except psycopg.OperationalError:
        raise HTTPException(503, "the database is not available") from None
    with connection:
        connection.read_only = True
        yield connection


Database = Annotated[psycopg.Connection[Any], Depends(get_connection)]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/repositories")
def repositories(settings: Configured, connection: Database) -> list[dict[str, Any]]:
    """The public repositories, the APIs watched for each, and their newest jobs."""
    return store.load_monitoring(connection, sorted(settings.public_repositories))


@app.get("/repositories/{owner}/{name}/run")
def latest_run(owner: str, name: str, settings: Configured, connection: Database) -> dict[str, Any]:
    """The newest run that tried a repair, with the source code it read."""
    repository = f"{owner}/{name}"
    run = None
    if repository in settings.public_repositories:
        run = store.load_run(connection, repository)
    if run is None:  # the same answer for a private repository, so it does not reveal one
        raise HTTPException(404, "no public run")
    return run
