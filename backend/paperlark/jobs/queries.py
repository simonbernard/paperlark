from typing import Any

from psycopg_pool import ConnectionPool


def list_jobs(pool: ConnectionPool, limit: int, offset: int) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        return conn.execute(
            """
            SELECT id, kind, payload, status, priority, attempts, max_attempts,
                   available_at, lease_expires_at, result, last_error, created_at, updated_at
            FROM jobs
            ORDER BY created_at DESC, id DESC
            LIMIT %s OFFSET %s
            """,
            (limit, offset),
        ).fetchall()
