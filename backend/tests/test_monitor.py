import asyncio
import json
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest

from fireplace import fetch as fetching
from fireplace import monitor
from fireplace.config import Settings
from fireplace.fetch import FetchError, fetch, is_public
from fireplace.graph import store
from fireplace.orchestrator import queue, worker
from fireplace.orchestrator.queue import Job
from fireplace.repair import Report
from fireplace.runtime.sprites import SpritesRuntime
from fireplace_agent import openapi

live = pytest.mark.skipif(not os.getenv("FIREPLACE_LIVE_TESTS"), reason="uses the real database")
EXAMPLES = Path(__file__).parents[2] / "examples/demo_api"
V1, V2 = ((EXAMPLES / f"openapi.v{n}.yaml").read_text(encoding="utf-8") for n in (1, 2))
URL = "https://api.example.com/openapi.yaml"
JOB = Job(uuid4(), uuid4(), "investigate", {}, 1)


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fdaa::3", "100.64.0.1", "224.0.0.1"]
    + ["::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::", "0.0.0.0"],
)
def test_private_addresses_are_refused(address: str) -> None:
    assert not is_public(address)
    with pytest.raises(FetchError, match="public internet"):
        fetch(URL, resolver=lambda *_: ["93.184.215.14", address])


@pytest.mark.parametrize(
    "url", ["http://example.com/a", "file:///etc/passwd", "https://a:b@c.com/"]
)
def test_only_plain_https_addresses_are_used(url: str) -> None:
    with pytest.raises(FetchError, match="https"):
        fetch(url, resolver=lambda *_: ["93.184.215.14"])


def served(respond: Callable[[httpx.Request], httpx.Response], hosts: dict[str, str]) -> str:
    return fetch(
        URL, resolver=lambda host, _: [hosts[host]], transport=httpx.MockTransport(respond)
    )


def test_the_checked_address_is_the_one_connected_to() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.215.14"
        assert request.headers["Host"] == "api.example.com"
        assert request.extensions["sni_hostname"] == "api.example.com"
        return httpx.Response(200, text="hello")

    assert served(respond, {"api.example.com": "93.184.215.14"}) == "hello"


def test_a_redirect_to_a_private_address_is_refused() -> None:
    hosts = {"api.example.com": "93.184.215.14", "inside.example.com": "10.0.0.1"}
    redirect = httpx.Response(302, headers={"Location": "https://inside.example.com/"})
    with pytest.raises(FetchError, match="public internet"):
        served(lambda _: redirect, hosts)


def test_large_files_and_errors_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    hosts = {"api.example.com": "93.184.215.14"}
    with pytest.raises(FetchError, match="HTTP 404"):
        served(lambda _: httpx.Response(404), hosts)
    monkeypatch.setattr(fetching, "MAX_BYTES", 10)
    with pytest.raises(FetchError, match="too large"):
        served(lambda _: httpx.Response(200, text="x" * 11), hosts)


def test_yaml_with_number_and_word_keys_can_be_saved() -> None:
    document = openapi.parse("paths: {/a: {get: {responses: {200: {}, default: {}}}}}")
    assert json.dumps(document, sort_keys=True)
    assert set(document["paths"]["/a"]["get"]["responses"]) == {"200", "default"}


def test_a_small_file_that_expands_enormously_is_refused() -> None:
    names = "abcdefghij"
    lines = ["a: &a [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"{b}: &{b} [{', '.join([f'*{a}'] * 10)}]" for a, b in pairwise(names)]
    with pytest.raises(ValueError, match="too large"):
        openapi.parse("\n".join(lines))


class Log:
    """Stands in for the queue, and records what the worker told it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, job: Job | None = JOB) -> None:
        self.calls: list[Any] = []
        self.renewed = threading.Event()
        monkeypatch.setattr(queue, "claim", lambda *_: job)
        monkeypatch.setattr(queue, "fail", lambda _, __, error: self.calls.append(error))
        monkeypatch.setattr(queue, "succeed", lambda _, __, result: self.calls.append(result) or 1)
        monkeypatch.setattr(queue, "renew", lambda *_: self.renewed.set() or True)


def connect() -> Any:
    return nullcontext()


def test_worker_saves_results_and_failures_without_their_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fails(job: Job) -> dict[str, Any]:
        raise RuntimeError("password=hunter2")

    log = Log(monkeypatch)
    assert worker.work_one(connect, lambda _: {"status": "reported"})
    assert worker.work_one(connect, fails) is False
    assert log.calls == [{"status": "reported"}, "RuntimeError"]
    Log(monkeypatch, None)
    assert worker.work_one(connect, fails) is None


def test_a_stopped_worker_returns_its_job(monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(job: Job) -> dict[str, Any]:
        raise SystemExit("stopped")

    log = Log(monkeypatch)
    with pytest.raises(SystemExit):
        worker.work_one(connect, stopped)
    assert log.calls == ["SystemExit"]


def test_the_lease_is_renewed_while_a_job_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    log = Log(monkeypatch)
    with worker.lease(connect, JOB, every=0.01):
        assert log.renewed.wait(5)


def test_only_old_workspaces_are_deleted() -> None:
    now = datetime(2026, 12, 30, 12, tzinfo=UTC)
    old, recent = now - timedelta(hours=2), now - timedelta(minutes=59)
    leftovers = ["fireplace-0a1b2c3d", "fireplace-0a1b2c3d-r1", "fireplace-0a1b2c3d-v12"]
    leftovers.append("fireplace-sim-0a1b2c3d")
    kept = ["fireplace-gateway-main", "fireplace-gateway-0a1b2c3d", "fireplace-0a1b2c3d-main"]
    sprites = [(name, old) for name in leftovers + kept] + [("fireplace-ffffffff", recent)]
    deleted: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            deleted.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        listed = [
            {"name": name, "created_at": created.isoformat().replace("+00:00", "Z")}
            for name, created in sprites
        ]
        return httpx.Response(200, json={"sprites": listed})

    runtime = SpritesRuntime("token", transport=httpx.MockTransport(respond))
    assert asyncio.run(worker.delete_leftovers(runtime, now)) == leftovers
    assert deleted == leftovers


def test_a_failed_cleanup_does_not_stop_the_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unavailable(*_: object) -> dict[str, datetime]:
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(SpritesRuntime, "created", unavailable)
    worker.clean_up(Settings(SPRITES_TOKEN="token"))


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[Any]]:
    url = Settings().database_url
    assert url is not None
    with psycopg.connect(url.get_secret_value()) as opened:
        # Real specifications and jobs are set aside. Nothing from a test is kept.
        opened.execute("update api_specs set last_checked_at = 'infinity'")
        opened.execute("update jobs set run_after = 'infinity', lease_expires_at = 'infinity'")
        yield opened
        opened.rollback()


def due(connection: psycopg.Connection[Any]) -> None:
    connection.execute(
        "update api_specs set last_checked_at = now() - interval '2 days' where url = %s", [URL]
    )


@live
def test_live_a_breaking_change_is_queued_once_and_a_bad_file_is_survived(
    connection: psycopg.Connection[Any],
) -> None:
    settings = Settings()
    monitor.register(connection, "test/monitor", URL, "demo", 24, lambda _: V1)

    def check(text: str) -> monitor.Checked:
        due(connection)
        return monitor.check_due(connection, settings, lambda _: text)

    assert monitor.check_due(connection, settings, lambda _: V2) == monitor.Checked(0, 0)  # not due
    assert check(V1) == monitor.Checked(0, 0)
    unstorable = json.dumps({"openapi": "3.0.0", "info": {"title": "\0"}, "paths": {}})
    for bad in ("[", "<html>", unstorable):
        assert check(bad) == monitor.Checked(1, 0)
    assert check(V2) == monitor.Checked(0, 1)
    assert check(V2) == monitor.Checked(0, 0)

    job = queue.claim(connection)
    assert job is not None and job.role == "investigate"
    old, new = (store.load_version(connection, UUID(job.payload[k])) for k in
                ("old_version", "new_version"))  # fmt: skip
    assert (old, new) == (openapi.parse(V1), openapi.parse(V2))


@live
def test_live_repairs_need_permission_and_open_one_pull_request(
    connection: psycopg.Connection[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings()
    monitor.register(connection, "test/monitor", URL, "demo", 24, lambda _: V1)
    due(connection)
    monitor.check_due(connection, settings, lambda _: V2)
    asked: list[bool] = []

    async def fake(*_: Any, report_only: bool, **__: Any) -> Report:
        asked.append(report_only)
        return Report("reported", ["a.py::f"])

    monkeypatch.setattr(worker, "repair", fake)

    def run_next() -> dict[str, Any]:
        job = queue.claim(connection)
        assert job is not None and queue.renew(connection, job)
        result = worker.investigate(lambda: nullcontext(connection), settings, job)  # type: ignore[arg-type,return-value]
        assert queue.succeed(connection, job, result)
        assert not queue.renew(connection, job)
        return result

    assert run_next()["status"] == "reported"
    assert monitor.request_repairs(connection, "test/monitor") == 1  # approved once
    run_next()
    assert monitor.set_auto_repair(connection, "test/monitor", True)
    connection.execute("update jobs set payload = payload - 'approved'")
    monitor.request_repairs(connection, "test/monitor")
    run_next()
    assert asked == [True, False, False]

    monkeypatch.setattr(store, "find_repair", lambda *_: 7)
    monitor.request_repairs(connection, "test/monitor")
    assert run_next() == {"status": "pull_request", "pull_request_number": 7}
    assert len(asked) == 3
    assert monitor.request_repairs(connection, "test/monitor") == 0
