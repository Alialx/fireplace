"""Watches registered API specifications and queues a job for each breaking change.

uv run python -m fireplace.monitor add OWNER/NAME URL [--provider NAME] [--every HOURS]
uv run python -m fireplace.monitor list
uv run python -m fireplace.monitor auto-repair OWNER/NAME on|off
uv run python -m fireplace.monitor repair OWNER/NAME
"""

import argparse
import json
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import psycopg
from psycopg import Connection

from fireplace.config import Settings
from fireplace.fetch import FetchError, check_url, fetch
from fireplace.github.connector import NotAllowed
from fireplace.graph import store
from fireplace.orchestrator import queue
from fireplace.services import NotConfigured, Services
from fireplace_agent import openapi
from fireplace_agent.contracts import ApiChange
from fireplace_agent.roles.sentinel import compare

ROLE = "investigate"
RETRY_AFTER = timedelta(minutes=30)
# What one bad specification can cause. It must not stop the others from being checked.
UNUSABLE = (
    FetchError,
    ValueError,
    RuntimeError,
    OSError,
    subprocess.SubprocessError,
    psycopg.DataError,
)
Fetch = Callable[[str], str]


@dataclass(frozen=True)
class Checked:
    failed: int
    queued: int


def write_versions(folder: Path, old: dict[str, Any], new: dict[str, Any]) -> tuple[Path, Path]:
    paths = folder / "old.json", folder / "new.json"
    for path, document in zip(paths, (old, new), strict=True):
        path.write_text(json.dumps(document), encoding="utf-8")
    return paths


def breaking_changes(
    settings: Settings, old: dict[str, Any], new: dict[str, Any], provider: str
) -> list[ApiChange]:
    with tempfile.TemporaryDirectory() as folder:
        paths = write_versions(Path(folder), old, new)
        changes = compare(*paths, provider, settings.oasdiff_path)
    return [change for change in changes if change.breaking]


def register(
    connection: Connection[Any],
    repository: str,
    url: str,
    provider: str,
    hours: int,
    fetch: Fetch = fetch,
) -> None:
    """Start watching a specification. The version it has now is what the code is written for."""
    document = openapi.parse(fetch(url))
    repository_id = store.save_repository(connection, repository, 0)
    version = store.save_spec(connection, repository_id, provider, url, document)
    connection.execute(
        "update api_specs set provider = %s, check_interval = make_interval(hours => %s),"
        " current_version_id = coalesce(current_version_id, %s), last_error = null,"
        # Watched before, and changed since: leave that to the next check.
        " last_checked_at = case when coalesce(current_version_id, %s) = %s then now() end"
        " where repository_id = %s and url = %s",
        [provider, hours, version, version, version, repository_id, url],
    )


def _check_next(
    connection: Connection[Any], settings: Settings, fetch: Fetch, done: list[UUID]
) -> tuple[bool, bool] | None:
    """Check one specification that is due. Returns (failed, queued), or None if none is left.

    The new version and its job are saved together, so a crash can't lose a change.
    """
    with connection.transaction():
        row = connection.execute(
            "select s.id, s.repository_id, r.full_name, s.provider, s.url, v.id, v.document"
            " from api_specs s join repositories r on r.id = s.repository_id"
            " join api_spec_versions v on v.id = s.current_version_id"
            " where s.url like 'https://%%' and s.id <> all(%s) and (s.last_checked_at is null"
            "  or s.last_checked_at + s.check_interval <= now()"
            "  or (s.last_error is not null and s.last_checked_at + %s <= now()))"
            " order by s.last_checked_at nulls first limit 1 for update of s skip locked",
            [done, RETRY_AFTER],
        ).fetchone()
        if row is None:
            return None
        spec, repository_id, name, provider, url, current, old = row
        done.append(spec)
        label = f"{name}: {provider}"
        try:
            new = openapi.parse(fetch(url))
            with connection.transaction():  # PostgreSQL can't store everything JSON allows
                version = store.save_version(connection, spec, new)
            changes = breaking_changes(settings, old, new, provider) if version != current else []
        except UNUSABLE as error:
            message = str(error) if isinstance(error, FetchError) else type(error).__name__
            connection.execute(
                "update api_specs set last_error = %s, last_checked_at = now() where id = %s",
                [message, spec],
            )
            print(f"FAIL      {label}: {message}")
            return True, False
        connection.execute(
            "update api_specs set current_version_id = %s, last_checked_at = now(),"
            " last_error = null where id = %s",
            [version, spec],
        )
        if not changes:
            print(f"checked   {label}: {'no' if version == current else 'only safe'} changes")
            return False, False
        payload = {
            "repository": name,
            "provider": provider,
            "old_version": str(current),
            "new_version": str(version),
        }
        key = f"{ROLE}:{spec}:{current}:{version}"
        added = queue.enqueue(connection, repository_id, ROLE, payload, key)
        print(f"BREAKING  {label}: {len(changes)} changes, {'queued' if added else 'known'}")
        return False, added


def check_due(connection: Connection[Any], settings: Settings, fetch: Fetch = fetch) -> Checked:
    """Check every specification whose interval has passed. A failed one is tried again sooner."""
    done: list[UUID] = []
    failed = queued = 0
    while (result := _check_next(connection, settings, fetch, done)) is not None:
        failed += result[0]
        queued += result[1]
    return Checked(failed, queued)


def set_auto_repair(connection: Connection[Any], repository: str, allowed: bool) -> bool:
    cursor = connection.execute(
        "update repositories set auto_repair = %s where full_name = %s", [allowed, repository]
    )
    return cursor.rowcount == 1


def request_repairs(connection: Connection[Any], repository: str) -> int:
    """Queue a repair for each change that was reported, not solved, or given up on."""
    rows = connection.execute(
        "select j.id, j.payload from jobs j join repositories r on r.id = j.repository_id"
        " where r.full_name = %s and j.role = %s and (j.status = 'failed' or"
        "  (j.status = 'succeeded' and j.result->>'status' in ('reported', 'unresolved')))",
        [repository, ROLE],
    ).fetchall()
    return sum(queue.restart(connection, row[0], row[1] | {"approved": True}) for row in rows)


def _list(connection: Connection[Any]) -> None:
    rows = connection.execute(
        "select r.full_name, r.auto_repair, s.provider, s.url, s.last_checked_at, s.last_error"
        " from api_specs s join repositories r on r.id = s.repository_id"
        " where s.url like 'https://%' order by 1, 3"
    ).fetchall()
    for name, allowed, provider, url, checked, error in rows:
        mode = "repairs automatically" if allowed else "reports only"
        when = f"last checked {checked:%Y-%m-%d %H:%M %Z}" if checked else "not checked yet"
        print(f"{name}: {provider}, {mode}, {when}\n  {url}")
        if error:
            print(f"  last check failed: {error}")
    jobs = connection.execute(
        "select r.full_name, j.status, j.attempts, j.result from jobs j"
        " join repositories r on r.id = j.repository_id where j.role = %s"
        " order by j.created_at desc limit 10",
        [ROLE],
    ).fetchall()
    for name, status, attempts, result in jobs:
        detail = (result or {}).get("status") or (result or {}).get("error") or ""
        print(f"job {name}: {status} {detail} (attempt {attempts})")
    if not rows and not jobs:
        print("nothing is being watched")


def _hours(value: str) -> int:
    hours = int(value)
    if not 1 <= hours <= 24 * 365:
        raise ValueError
    return hours


def main() -> None:
    parser = argparse.ArgumentParser(prog="fireplace.monitor")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="watch a specification")
    add.add_argument("repository", help="OWNER/NAME on GitHub")
    add.add_argument("url", help="https:// address of an OpenAPI document")
    add.add_argument("--provider", help="a name for the API; its host name by default")
    add.add_argument("--every", type=_hours, default=24, help="hours between checks")
    commands.add_parser("list", help="show what is watched, and recent jobs")
    allow = commands.add_parser("auto-repair", help="allow or stop automatic repairs")
    allow.add_argument("repository")
    allow.add_argument("state", choices=["on", "off"])
    now = commands.add_parser("repair", help="repair changes that were reported or not solved")
    now.add_argument("repository")
    options = parser.parse_args()

    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("FIREPLACE_DATABASE_URL is not set")
    with psycopg.connect(settings.database_url.get_secret_value()) as connection:
        if options.command == "add":
            try:
                Services(settings).github().token_for(options.repository)
                provider = options.provider or check_url(options.url).host
                register(connection, options.repository, options.url, provider, options.every)
            except httpx.HTTPStatusError as error:
                code = error.response.status_code
                raise SystemExit(f"GitHub does not allow this repository ({code})") from None
            except NotConfigured:
                raise SystemExit("GitHub is not configured") from None
            except NotAllowed as error:
                raise SystemExit(str(error)) from None
            except (FetchError, ValueError) as error:
                raise SystemExit(f"the specification can't be used: {error}") from None
            print(f"watching {provider} for {options.repository}, every {options.every} hours")
        elif options.command == "list":
            _list(connection)
        elif options.command == "auto-repair":
            if not set_auto_repair(connection, options.repository, options.state == "on"):
                raise SystemExit("this repository is not known; use `add` first")
            print(f"automatic repairs are {options.state} for {options.repository}")
        else:
            print(f"queued {request_repairs(connection, options.repository)} repairs")


if __name__ == "__main__":
    main()
