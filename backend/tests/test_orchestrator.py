import json
import os
import tarfile
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest

from fireplace.api.app import repositories
from fireplace.config import Settings
from fireplace.graph import store
from fireplace.orchestrator import queue
from fireplace.orchestrator.simulate import judge
from fireplace.runtime import ExecResult
from fireplace.runtime.archive import pack
from fireplace_agent.contracts import GraphEdge, GraphNode, RepositoryMap

live = pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses the real database")


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[Any]]:
    url = Settings().database_url
    assert url is not None
    with psycopg.connect(url.get_secret_value()) as opened:
        yield opened
        opened.rollback()  # nothing from a test is kept


@pytest.fixture
def repository(connection: psycopg.Connection[Any]) -> UUID:
    return store.save_repository(connection, "test/queue", 0)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (0, 1, "breaks"),
        (0, 0, "still_works"),
        (1, 1, "already_failing"),
        (0, 4, "inconclusive"),
        (5, 1, "inconclusive"),
    ],
)
def test_only_new_failures_count_as_a_break(before: int, after: int, expected: str) -> None:
    assert judge(ExecResult(before, "", ""), ExecResult(after, "", "")) == expected


def test_archive_leaves_out_secrets_and_installed_packages(tmp_path: Path) -> None:
    for name in ("app.py", ".env", "key.pem", ".venv/lib.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    with tarfile.open(fileobj=BytesIO(pack(tmp_path))) as archive:
        assert [item.name for item in archive if item.isfile()] == ["./app.py"]


@live
def test_live_queue_runs_each_job_once_and_recovers(
    connection: psycopg.Connection[Any], repository: UUID
) -> None:
    connection.execute("update jobs set run_after = 'infinity' where status = 'queued'")
    assert queue.enqueue(connection, repository, "sentinel", {"a": 1}, "test-key")
    assert not queue.enqueue(connection, repository, "sentinel", {"a": 1}, "test-key")
    first = queue.claim(connection)
    assert first is not None and first.payload == {"a": 1}
    assert queue.claim(connection) is None

    connection.execute(
        "update jobs set lease_expires_at = now() - interval '1 second' where id = %s", [first.id]
    )
    second = queue.claim(connection)
    assert second is not None and (second.id, second.attempts) == (first.id, 2)
    assert not queue.succeed(connection, first, {})  # the first worker lost its lease
    assert queue.succeed(connection, second, {"done": True})
    assert queue.claim(connection) is None


@live
def test_live_graph_closes_edges_that_disappear(
    connection: psycopg.Connection[Any], repository: UUID
) -> None:
    a, b, c = (GraphNode(kind="function", key=key) for key in "abc")
    old = GraphEdge(source=a, target=b, kind="calls")
    new = GraphEdge(source=a, target=c, kind="calls")
    store.save_map(connection, repository, RepositoryMap(nodes=[a, b], edges=[old]), "1", "x")
    store.save_map(connection, repository, RepositoryMap(nodes=[a, c], edges=[new]), "2", "x")
    rows = connection.execute(
        "select commit_sha, valid_to is null from graph_edges where repository_id = %s"
        " order by commit_sha",
        [repository],
    ).fetchall()
    assert rows == [("1", False), ("2", True)]


@live
def test_live_mapping_one_api_leaves_the_others_open(
    connection: psycopg.Connection[Any], repository: UUID
) -> None:
    def api(provider: str, path: str) -> RepositoryMap:
        source, function = (
            GraphNode(kind="provider", key=provider),
            GraphNode(kind="function", key="f"),
        )
        endpoint = GraphNode(kind="endpoint", key=f"GET {path}")
        field = GraphNode(kind="field", key=f"GET {path}#name")
        edges = [
            GraphEdge(source=source, target=endpoint, kind="contains"),
            GraphEdge(source=function, target=field, kind="depends_on"),
        ]
        return RepositoryMap(nodes=[source, function, endpoint, field], edges=edges)

    store.save_map(connection, repository, api("one", "/a"), "1", "one")
    store.save_map(connection, repository, api("two", "/b"), "2", "two")
    store.save_map(connection, repository, api("two", "/c"), "3", "two")
    rows = connection.execute(
        "select commit_sha, count(*) from graph_edges where repository_id = %s"
        " and valid_to is null group by 1 order by 1",
        [repository],
    ).fetchall()
    assert rows == [("1", 2), ("3", 2)]


@live
def test_live_the_newest_run_with_a_repair_is_shown(
    connection: psycopg.Connection[Any], repository: UUID
) -> None:
    for number, repairs in enumerate(([], [{"strategy": "a"}], [{"strategy": "b"}], [])):
        store.save_run(connection, repository, {"repairs": repairs})
        connection.execute(
            "update runs set created_at = now() + make_interval(secs => %s)"
            " where repository_id = %s and created_at = now()",
            [number + 1, repository],
        )
    assert store.load_run(connection, "test/queue") == {"repairs": [{"strategy": "b"}]}
    assert store.load_run(connection, "test/other") is None


@live
def test_live_monitoring_lists_only_what_was_asked_for(
    connection: psycopg.Connection[Any], repository: UUID
) -> None:
    other = store.save_repository(connection, "test/other", 0)
    for each in (repository, other):
        store.save_spec(connection, each, "demo", "https://api.example.com/a.yaml", {})
        store.save_spec(connection, each, "demo", "file:demo/a.yaml", {})
        for number in range(6):
            payload = {"provider": f"p{number}"}
            queue.enqueue(connection, each, "investigate", payload, f"{each}:{number}")
    settings = Settings(FIREPLACE_PUBLIC_REPOSITORIES="test/queue,test/unknown")
    [shown] = repositories(settings, connection)
    assert (shown["name"], shown["auto_repair"], len(shown["jobs"])) == ("test/queue", False, 5)
    [watched] = shown["watching"]
    assert (watched["url"], watched["every_hours"]) == ("https://api.example.com/a.yaml", 24)
    assert watched["failing"] is False
    json.dumps(shown, default=str)
