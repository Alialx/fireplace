"""Deletes leftover workspaces, checks watched API specifications, then runs the queued jobs.

uv run python -m fireplace.orchestrator.worker [--once]
"""

import argparse
import asyncio
import re
import signal
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import psycopg

from fireplace.check import describe
from fireplace.config import Settings
from fireplace.graph import store
from fireplace.monitor import ROLE, check_due, write_versions
from fireplace.orchestrator import queue
from fireplace.orchestrator.queue import Job
from fireplace.repair import repair
from fireplace.runtime.sprites import SpritesError, SpritesRuntime

LEASE_SECONDS = 900
POLL_SECONDS = 60
# The names given in `repair` and `simulate`. The token also reaches the gateway Sprite, which
# holds the database, so a name must match completely.
WORKSPACE = re.compile(r"fireplace-(sim-[0-9a-f]{8}|[0-9a-f]{8}(-[rv][0-9]+)?)")
LEFTOVER_AFTER = timedelta(hours=1)  # a repair takes minutes, and may be running elsewhere

Connect = Callable[[], psycopg.Connection[Any]]
Run = Callable[[Job], dict[str, Any]]


@contextmanager
def lease(connect: Connect, job: Job, every: float = LEASE_SECONDS / 3) -> Iterator[None]:
    """Keep a job's lease while it runs. A thread, because a job may block its event loop."""
    stop = threading.Event()

    def renew() -> None:
        while not stop.wait(every):
            try:
                with connect() as connection:
                    if not queue.renew(connection, job, LEASE_SECONDS):
                        print("the job's lease was lost, so its result will not be saved")
                        return
            except psycopg.Error as error:
                print(f"could not renew the lease: {describe(error)}")  # tried again next time

    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=30)


async def delete_leftovers(runtime: SpritesRuntime, now: datetime) -> list[str]:
    """Delete workspaces whose worker was killed before it could. Returns their names."""
    deleted = []
    for name, created in (await runtime.created("fireplace-")).items():
        if WORKSPACE.fullmatch(name) and now - created > LEFTOVER_AFTER:
            await runtime.destroy(name)
            print(f"deleted   leftover workspace {name}")
            deleted.append(name)
    return deleted


def clean_up(settings: Settings) -> None:
    """Delete leftover workspaces. A failure is tried again next time, and stops nothing else."""
    if settings.sprites_token is None:
        return
    token = settings.sprites_token.get_secret_value()

    async def run() -> None:
        async with SpritesRuntime(token) as runtime:
            await delete_leftovers(runtime, datetime.now(UTC))

    try:
        asyncio.run(run())
    except (httpx.HTTPError, SpritesError) as error:
        print(f"could not delete leftover workspaces: {describe(error)}")


def work_one(connect: Connect, run: Run) -> bool | None:
    """Run the next job. Returns whether it succeeded, or None if there was nothing to do."""
    with connect() as connection:
        job = queue.claim(connection, LEASE_SECONDS)
    if job is None:
        return None
    print(f"job       {job.role} {job.payload.get('repository', '')} (attempt {job.attempts})")
    try:
        with lease(connect, job):
            result = run(job)
    except BaseException as error:
        with connect() as connection:
            queue.fail(connection, job, describe(error))
        if not isinstance(error, Exception):
            raise  # told to stop: the job is back in the queue
        print(f"FAIL      {describe(error)}")
        return False
    with connect() as connection:
        saved = queue.succeed(connection, job, result)
    print(f"done      {result.get('status', '')}")
    return saved


def investigate(connect: Connect, settings: Settings, job: Job) -> dict[str, Any]:
    """Report one API change, or repair it if that is allowed for the repository."""
    if job.role != ROLE:
        raise ValueError(f"no worker handles the role {job.role}")
    payload = job.payload
    versions = UUID(payload["old_version"]), UUID(payload["new_version"])
    with connect() as connection:
        # The branch may have moved since an earlier attempt, which would look like new work.
        opened = store.find_repair(connection, job.repository_id, versions)
        allowed = store.may_repair(connection, job.repository_id)
        old, new = (store.load_version(connection, version) for version in versions)
    if opened is not None:
        return {"status": "pull_request", "pull_request_number": opened}
    with tempfile.TemporaryDirectory() as folder:
        paths = write_versions(Path(folder), old, new)
        report = asyncio.run(
            repair(
                settings,
                payload["repository"],
                *paths,
                payload["provider"],
                versions=versions,
                report_only=not (allowed or payload.get("approved")),
            )
        )
    return {
        "status": report.status,
        "affected": report.affected,
        "pull_request": report.pull_request,
    }


def _stop(*_: object) -> None:
    raise SystemExit("stopped")  # unwinds, so workspaces are deleted and the job is returned


def main() -> int:
    parser = argparse.ArgumentParser(prog="fireplace.orchestrator.worker")
    parser.add_argument("--once", action="store_true", help="stop when there is nothing to do")
    options = parser.parse_args()
    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("FIREPLACE_DATABASE_URL is not set")
    url = settings.database_url.get_secret_value()
    signal.signal(signal.SIGTERM, _stop)

    def connect() -> psycopg.Connection[Any]:
        return psycopg.connect(url, connect_timeout=10)

    def run(job: Job) -> dict[str, Any]:
        return investigate(connect, settings, job)

    while True:
        failed = False
        clean_up(settings)
        try:
            with connect() as connection:
                failed = check_due(connection, settings).failed > 0
            while (done := work_one(connect, run)) is not None:
                failed = failed or not done
        except psycopg.OperationalError as error:
            if options.once:
                raise SystemExit(f"the database is not available: {describe(error)}") from None
            print(f"the database is not available: {describe(error)}")
        if options.once:
            return int(failed)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
