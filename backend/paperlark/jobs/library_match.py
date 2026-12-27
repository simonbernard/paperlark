"""The library job: bring every stale document up to date with the folders.

Every library change outside the matcher requests this job (`request`);
requests while it runs lead to exactly one more run. The matcher's own changes
request nothing, so a run without stale documents ends the chain and calls no
model. A run yields after each document while a job of higher priority, such
as an upload, waits; it asks to run again and continues afterwards.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.core.config import Settings
from paperlark.core.models import ModelClient
from paperlark.db.tenancy import TenantPool
from paperlark.jobs import fence as fencing
from paperlark.jobs.fence import Fence
from paperlark.jobs.kinds import (
    LIBRARY_PRIORITY, MATCH_LIBRARY, MATCH_LIBRARY_DELAY_SECONDS, match_library_job_id,
)
from paperlark.jobs.queue import enqueue_coalesced
from paperlark.library import changes, documents, knowledge, matching

logger = logging.getLogger(__name__)


def request(connection: Connection[Any], delay_seconds: float = MATCH_LIBRARY_DELAY_SECONDS) -> None:
    """Ask for a run for the connection's tenant within the caller's transaction."""
    row = connection.execute("SELECT paperlark_tenant() AS tenant_id").fetchone()
    if row is None or row["tenant_id"] is None:
        raise ValueError("The connection is bound to no tenant")
    enqueue_coalesced(
        connection, MATCH_LIBRARY, match_library_job_id(row["tenant_id"]), delay_seconds,
        priority=LIBRARY_PRIORITY,
    )


def match_document(
    pool: TenantPool, models: ModelClient, settings: Settings, document_id: UUID,
    fence: Fence | None = None, folder_knowledge: knowledge.Knowledge | None = None,
) -> dict[str, Any]:
    """Match one document outside the document pipeline; an unusable answer is stored as such."""
    with pool.connection(timeout=5) as connection:
        input = matching.load_input(connection, document_id, folder_knowledge)
    try:
        choice: matching.Choice | None = matching.ask(models, settings, input)
    except ValueError:
        logger.warning("Could not match document %s with folders", document_id)
        choice = None
    with pool.connection(timeout=5) as connection, connection.transaction():
        # Lock order: library lock, then the job's fence.
        changes.lock(connection)
        fencing.check(fence, connection)
        return matching.apply(connection, input, choice)


def match_library(
    pool: TenantPool, models: ModelClient, settings: Settings,
    fence: Fence | None = None, should_yield: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    with pool.connection(timeout=5) as connection:
        folder_knowledge = knowledge.load(connection)
        stale = knowledge.stale(connection, folder_knowledge)
    matched = outdated = 0
    for index, document_id in enumerate(stale):
        if index and should_yield():
            with pool.connection(timeout=5) as connection:
                request(connection, delay_seconds=0)
            return {"stale": len(stale), "matched": matched, "outdated": outdated, "yielded": True}
        try:
            result = match_document(pool, models, settings, document_id, fence, folder_knowledge)
        except documents.DocumentNotFound:
            continue
        if result["outdated"]:
            outdated += 1
            # Matching the rest against the old folders would be outdated as well.
            with pool.connection(timeout=5) as connection:
                folder_knowledge = knowledge.load(connection)
        else:
            matched += 1
    if outdated:
        with pool.connection(timeout=5) as connection:
            request(connection, delay_seconds=0)
    return {"stale": len(stale), "matched": matched, "outdated": outdated, "yielded": False}
