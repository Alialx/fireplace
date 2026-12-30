import re
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from fireplace import check
from fireplace.api.app import app, get_connection, get_settings
from fireplace.config import Settings
from fireplace.graph import store
from fireplace.graph.models import EdgeKind, NodeKind

ROOT = Path(__file__).parents[2]


def test_health() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    """The API with one public repository, and no database."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, FIREPLACE_PUBLIC_REPOSITORIES="me/open, me/empty"
    )
    app.dependency_overrides[get_connection] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_only_public_repositories_are_shown(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = {"me/open": {"provider": "demo"}, "me/secret": {"provider": "demo"}}
    monkeypatch.setattr(store, "load_run", lambda _, name: runs.get(name))
    monkeypatch.setattr(store, "load_monitoring", lambda _, names: [{"name": n} for n in names])
    assert client.get("/repositories/me/open/run").json() == {"provider": "demo"}
    secret, empty = (client.get(f"/repositories/me/{name}/run") for name in ("secret", "empty"))
    assert (secret.status_code, secret.json()) == (empty.status_code, empty.json())
    assert secret.status_code == 404
    assert client.get("/repositories").json() == [{"name": "me/empty"}, {"name": "me/open"}]
    assert Settings(_env_file=None, FIREPLACE_PUBLIC_REPOSITORIES="").public_repositories == set()


def test_a_missing_database_is_reported_without_details(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise psycopg.OperationalError("password=hunter2")

    monkeypatch.setattr(psycopg, "connect", refuse)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, FIREPLACE_DATABASE_URL="postgresql://x"
    )
    try:
        reply = TestClient(app).get("/repositories")
    finally:
        app.dependency_overrides.clear()
    assert (reply.status_code, "hunter2" in reply.text) == (503, False)


def test_example_environment_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FIREPLACE_GITHUB", "GITHUB_APP_ID", "PINECONE_INDEX", "SPRITES_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=ROOT / ".env.example")
    assert (settings.github_route, settings.pinecone_index) == ("connector", "fireplace")
    assert Settings(_env_file=None, GITHUB_APP_ID="1").github_route == "app"
    assert settings.sprites_token is None


def test_migration_allows_every_graph_kind() -> None:
    sql = (ROOT / "backend/migrations/0001_initial.sql").read_text(encoding="utf-8")
    allowed = [set(re.findall(r"'(\w+)'", m)) for m in re.findall(r"kind in \((.*?)\)", sql, re.S)]
    assert allowed == [set(NodeKind), set(EdgeKind)]


def test_connection_check_never_prints_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def leaky(settings: Settings) -> str:
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(check, "CHECKS", {"database": leaky})
    assert check.main() == 1
    assert capsys.readouterr().out == "FAIL  database: RuntimeError\n"
