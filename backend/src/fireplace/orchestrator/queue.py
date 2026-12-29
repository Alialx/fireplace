"""A job queue in PostgreSQL. Callers control the transaction."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Job:
    id: UUID
    repository_id: UUID
    role: str
    payload: dict[str, Any]
    attempts: int


def enqueue(
    connection: Connection[Any],
    repository_id: UUID,
    role: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> bool:
    """Add a job. Returns False if one with the same key was already added."""
    cursor = connection.execute(
        "insert into jobs (repository_id, role, payload, idempotency_key)"
        " values (%s, %s, %s, %s) on conflict (idempotency_key) do nothing",
        [repository_id, role, Jsonb(payload), idempotency_key],
    )
    return cursor.rowcount == 1


def claim(connection: Connection[Any], lease_seconds: int = 900) -> Job | None:
    """Take the next job. One whose worker stopped is offered again when its lease ends."""
    connection.execute(
        "update jobs set status = 'failed', lease_expires_at = null"
        " where status = 'running' and lease_expires_at < now() and attempts >= %s",
        [MAX_ATTEMPTS],
    )
    row = connection.execute(
        "update jobs set status = 'running', attempts = attempts + 1,"
        " lease_expires_at = now() + make_interval(secs => %s)"
        " where id = (select id from jobs"
        "   where (status = 'queued' and run_after <= now())"
        "      or (status = 'running' and lease_expires_at < now())"
        "   order by run_after for update skip locked limit 1)"
        " returning id, repository_id, role, payload, attempts",
        [lease_seconds],
    ).fetchone()
    return Job(*row) if row else None


def renew(connection: Connection[Any], job: Job, lease_seconds: int = 900) -> bool:
    """Extend a running job's lease. Returns False if it was lost to another worker."""
    cursor = connection.execute(
        "update jobs set lease_expires_at = now() + make_interval(secs => %s)"
        " where id = %s and status = 'running' and attempts = %s",
        [lease_seconds, job.id, job.attempts],
    )
    return cursor.rowcount == 1


def restart(connection: Connection[Any], job_id: UUID, payload: dict[str, Any]) -> bool:
    """Queue a finished job again, with all of its attempts."""
    cursor = connection.execute(
        "update jobs set status = 'queued', attempts = 0, run_after = now(), result = null,"
        " payload = %s where id = %s and status in ('failed', 'succeeded')",
        [Jsonb(payload), job_id],
    )
    return cursor.rowcount == 1


def succeed(connection: Connection[Any], job: Job, result: dict[str, Any]) -> bool:
    """Store a result. Returns False if the lease was lost to another worker."""
    cursor = connection.execute(
        "update jobs set status = 'succeeded', result = %s, lease_expires_at = null"
        " where id = %s and status = 'running' and attempts = %s",
        [Jsonb(result), job.id, job.attempts],
    )
    return cursor.rowcount == 1


def fail(connection: Connection[Any], job: Job, error: str) -> None:
    """Retry later, waiting longer each time, or give up after MAX_ATTEMPTS."""
    connection.execute(
        "update jobs set status = case when attempts >= %s then 'failed' else 'queued' end,"
        " run_after = now() + make_interval(secs => 30 * attempts * attempts),"
        " result = %s, lease_expires_at = null"
        " where id = %s and status = 'running' and attempts = %s",
        [MAX_ATTEMPTS, Jsonb({"error": error}), job.id, job.attempts],
    )
