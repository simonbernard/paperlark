"""Change feed: every change of documents, memberships, and folders, in order."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.jobs.kinds import MATCH_LIBRARY, MATCH_LIBRARY_DELAY_SECONDS, MATCH_LIBRARY_JOB_ID
from paperlark.jobs.queue import enqueue_coalesced

Row = dict[str, Any]


def lock(connection: Connection[Row]) -> None:
    """Serialize writers of the library for the rest of the transaction.

    Every transaction that changes documents, memberships, or folders takes this
    lock first, before any other lock, so changes commit in ID order and feed
    readers never skip an ID that becomes visible later.
    """
    connection.execute("SELECT pg_advisory_xact_lock(hashtext('paperlark.changes'))")


def record(
    connection: Connection[Row], kind: str, *,
    document_id: UUID | None = None, folder_id: UUID | None = None,
) -> None:
    """Log a change and ask the library job to bring every document up to date."""
    lock(connection)
    connection.execute(
        "INSERT INTO changes (kind, document_id, folder_id) VALUES (%s, %s, %s)",
        (kind, document_id, folder_id),
    )
    request_matching(connection)


def request_matching(connection: Connection[Row], delay_seconds: float = MATCH_LIBRARY_DELAY_SECONDS) -> None:
    enqueue_coalesced(connection, MATCH_LIBRARY, MATCH_LIBRARY_JOB_ID, delay_seconds)


def since(connection: Connection[Row], after: int, limit: int) -> list[Row]:
    return connection.execute(
        """
        SELECT id, kind, document_id, folder_id, created_at FROM changes
        WHERE id > %s ORDER BY id LIMIT %s
        """,
        (after, limit),
    ).fetchall()


def latest(connection: Connection[Row]) -> int:
    row = connection.execute("SELECT coalesce(max(id), 0) AS id FROM changes").fetchone()
    return row["id"] if row else 0
