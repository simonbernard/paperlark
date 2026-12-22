from dataclasses import dataclass
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


@dataclass(frozen=True)
class Job:
    id: UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    lease_token: UUID


class JobQueue:
    def __init__(
        self, pool: ConnectionPool, lease_seconds: int, default_max_attempts: int = 3
    ) -> None:
        self.pool = pool
        self.lease_seconds = lease_seconds
        self.default_max_attempts = default_max_attempts

    def enqueue(
        self, kind: str, payload: dict[str, Any], max_attempts: int | None = None,
        job_id: UUID | None = None,
    ) -> UUID:
        job_id = job_id or uuid4()
        if max_attempts is None:
            max_attempts = self.default_max_attempts
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, kind, payload, max_attempts)
                VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING
                """,
                (job_id, kind, Jsonb(payload), max_attempts),
            )
        return job_id

    def get(self, job_id: UUID) -> dict[str, Any] | None:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT status, result, payload FROM jobs WHERE id = %s", (job_id,)
            ).fetchone()

    def claim(self) -> Job | None:
        token = uuid4()
        with self.pool.connection() as conn:
            conn.execute(
                """
                UPDATE jobs SET status = 'failed', lease_token = NULL,
                    lease_expires_at = NULL, updated_at = now(),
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
                RETURNING job.id, job.kind, job.payload, job.attempts, job.max_attempts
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
        )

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
                """
                UPDATE jobs SET status = 'succeeded', result = %s, last_error = NULL,
                    lease_token = NULL, lease_expires_at = NULL, updated_at = now()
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

    def fail(self, job: Job, error: str) -> bool:
        delay = min(5 * 2 ** (job.attempts - 1), 300)
        with self.pool.connection() as conn:
            updated = conn.execute(
                """
                UPDATE jobs SET
                    status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
                    available_at = now() + make_interval(secs => %s),
                    last_error = %s, lease_token = NULL, lease_expires_at = NULL,
                    updated_at = now()
                WHERE id = %s AND status = 'running' AND lease_token = %s
                    AND lease_expires_at > now()
                """,
                (delay, error[:2000], job.id, job.lease_token),
            )
            return updated.rowcount == 1
