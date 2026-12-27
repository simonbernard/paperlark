from dataclasses import dataclass
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from paperlark.db.tenancy import TenantPool

DEFAULT_MAX_ATTEMPTS = 3
# Every way a run ends: a coalesced job asked to run again is queued anew instead.
FINISH = """
    status = CASE WHEN rerun THEN 'queued' ELSE {outcome} END,
    attempts = CASE WHEN rerun THEN 0 ELSE attempts END,
    available_at = CASE WHEN rerun THEN now() ELSE {available_at} END,
    rerun = false, lease_token = NULL, lease_expires_at = NULL, updated_at = now()
"""


def enqueue(
    connection: Connection, kind: str, payload: dict[str, Any], job_id: UUID | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS, priority: int = 0,
) -> UUID:
    """Add a job of the connection's tenant within the caller's transaction; an existing job ID is kept."""
    job_id = job_id or uuid4()
    connection.execute(
        """
        INSERT INTO jobs (id, kind, payload, max_attempts, priority)
        VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING
        """,
        (job_id, kind, Jsonb(payload), max_attempts, priority),
    )
    return job_id


def enqueue_coalesced(
    connection: Connection, kind: str, job_id: UUID, delay_seconds: float,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS, priority: int = 0,
) -> None:
    """Ask a job that has no payload to run: once if it waits, once more if it runs.

    Requests while the job waits are batched into its next run; a finished job
    is queued again after `delay_seconds`.
    """
    connection.execute(
        """
        INSERT INTO jobs (id, kind, payload, max_attempts, priority, available_at)
        VALUES (%s, %s, '{}', %s, %s, now() + make_interval(secs => %s))
        ON CONFLICT (id) DO UPDATE SET
            rerun = jobs.rerun OR jobs.status = 'running',
            status = CASE WHEN jobs.status IN ('succeeded', 'failed')
                THEN 'queued' ELSE jobs.status END,
            attempts = CASE WHEN jobs.status IN ('succeeded', 'failed')
                THEN 0 ELSE jobs.attempts END,
            available_at = CASE WHEN jobs.status IN ('succeeded', 'failed')
                THEN EXCLUDED.available_at ELSE jobs.available_at END,
            last_error = CASE WHEN jobs.status IN ('succeeded', 'failed')
                THEN NULL ELSE jobs.last_error END,
            updated_at = now()
        """,
        (job_id, kind, max_attempts, priority, delay_seconds),
    )


@dataclass(frozen=True)
class Job:
    id: UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    lease_token: UUID
    priority: int = 0
    tenant_id: UUID | None = None


class JobQueue:
    """Jobs of every tenant with the plain pool (the worker), of one tenant with a `TenantPool`."""

    def __init__(
        self, pool: ConnectionPool | TenantPool, lease_seconds: int, default_max_attempts: int = 3
    ) -> None:
        self.pool = pool
        self.lease_seconds = lease_seconds
        self.default_max_attempts = default_max_attempts

    def enqueue(
        self, kind: str, payload: dict[str, Any], max_attempts: int | None = None,
        job_id: UUID | None = None, connection: Connection | None = None, priority: int = 0,
    ) -> UUID:
        """Add a job; inside `connection` it commits together with the caller's changes."""
        if max_attempts is None:
            max_attempts = self.default_max_attempts
        if connection is not None:
            return enqueue(connection, kind, payload, job_id, max_attempts, priority)
        with self.pool.connection() as conn:
            return enqueue(conn, kind, payload, job_id, max_attempts, priority)

    def get(self, job_id: UUID) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT status, result, payload FROM jobs WHERE id = %s", (job_id,)
            ).fetchone()

    def claim(self) -> Job | None:
        token = uuid4()
        with self.pool.connection() as conn:
            conn.execute(
                f"""
                UPDATE jobs SET {FINISH.format(outcome="'failed'", available_at="available_at")},
                    last_error = 'Worker lease expired after final attempt'
                WHERE status = 'running' AND lease_expires_at <= now()
                    AND attempts >= max_attempts
                """
            )
            row = conn.execute(
                """
                WITH candidate AS (
                    SELECT id FROM jobs
                    WHERE attempts < max_attempts AND (
                        (status = 'queued' AND available_at <= now())
                        OR (status = 'running' AND lease_expires_at <= now())
                    )
                    ORDER BY priority DESC, created_at, id
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE jobs AS job SET status = 'running',
                    attempts = job.attempts + 1, lease_token = %s,
                    lease_expires_at = now() + make_interval(secs => %s),
                    updated_at = now()
                FROM candidate WHERE job.id = candidate.id
                RETURNING job.id, job.kind, job.payload, job.attempts, job.max_attempts,
                    job.priority, job.tenant_id
                """,
                (token, self.lease_seconds),
            ).fetchone()
        if row is None:
            return None
        return Job(
            id=row["id"],
            kind=row["kind"],
            payload=row["payload"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            lease_token=token,
            priority=row["priority"],
            tenant_id=row["tenant_id"],
        )

    def waiting_above(self, priority: int) -> bool:
        """Whether a job of higher priority could run now."""
        with self.pool.connection() as conn:
            return conn.execute(
                """
                SELECT 1 FROM jobs
                WHERE priority > %s AND attempts < max_attempts AND (
                    (status = 'queued' AND available_at <= now())
                    OR (status = 'running' AND lease_expires_at <= now())
                )
                LIMIT 1
                """,
                (priority,),
            ).fetchone() is not None

    def holds_lease(self, conn: Connection, job: Job) -> bool:
        """Lock the job row if this worker still holds its lease (fencing for result writes)."""
        return conn.execute(
            """
            SELECT 1 FROM jobs
            WHERE id = %s AND status = 'running' AND lease_token = %s AND lease_expires_at > now()
            FOR UPDATE
            """,
            (job.id, job.lease_token),
        ).fetchone() is not None

    def renew(self, job: Job) -> bool:
        with self.pool.connection() as conn:
            result = conn.execute(
                """
                UPDATE jobs SET lease_expires_at = now() + make_interval(secs => %s),
                    updated_at = now()
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_expires_at > now()
                """,
                (self.lease_seconds, job.id, job.lease_token),
            )
            return result.rowcount == 1

    def complete(
        self, job: Job, result: dict[str, Any],
        on_complete: Callable[[Connection], None] | None = None,
    ) -> bool:
        with self.pool.connection() as conn:
            updated = conn.execute(
                f"""
                UPDATE jobs SET {FINISH.format(outcome="'succeeded'", available_at="available_at")},
                    result = %s, last_error = NULL
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_expires_at > now()
                """,
                (Jsonb(result), job.id, job.lease_token),
            )
            if updated.rowcount != 1:
                return False
            if on_complete is not None:
                on_complete(conn)
            return True

    def fail(self, job: Job, error: str, retry: bool = True) -> bool:
        """Record a failure; retry later unless attempts are used up or `retry` is False."""
        delay = min(5 * 2 ** (job.attempts - 1), 300)
        with self.pool.connection() as conn:
            updated = conn.execute(
                f"""
                UPDATE jobs SET {FINISH.format(
                    outcome="CASE WHEN attempts >= max_attempts OR NOT %s THEN 'failed' ELSE 'queued' END",
                    available_at="now() + make_interval(secs => %s)",
                )},
                    last_error = %s
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_expires_at > now()
                """,
                (retry, delay, error[:2000], job.id, job.lease_token),
            )
            return updated.rowcount == 1
