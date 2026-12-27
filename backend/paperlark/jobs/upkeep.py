"""Upkeep the worker does between jobs: incoming files that no job will handle anymore.

Normally steps remove an upload's file after archiving it, the job handler
quarantines it after the last failed attempt, and the API removes it if
registering fails. This only catches what a crash left behind: files whose
upload was never registered, archived files not yet removed, and files of a
job whose last lease expired.
"""

from __future__ import annotations

import logging
from uuid import UUID

from paperlark.pipeline.runner import Runner

logger = logging.getLogger(__name__)
# Younger files may belong to an upload that is still being received or registered.
ORPHAN_SECONDS = 3600


def sweep_incoming(runner: Runner, older_than_seconds: float = ORPHAN_SECONDS) -> int:
    """Remove or quarantine incoming files nobody will process; returns how many.

    A directory that cannot be handled, e.g. one holding unexpected files, is
    logged and skipped so it never blocks the others.
    """
    handled = 0
    for upload_id in runner.incoming.waiting(older_than_seconds):
        try:
            handled += sweep(runner, upload_id)
        except (OSError, ValueError):
            logger.exception("Could not sweep incoming upload %s", upload_id)
    return handled


def sweep(runner: Runner, upload_id: UUID) -> int:
    with runner.store.connection() as connection:
        row = connection.execute(
            """
            SELECT u.content_id, j.status AS job_status
            FROM uploads AS u LEFT JOIN jobs AS j ON j.id = u.id
            WHERE u.id = %s
            """,
            (upload_id,),
        ).fetchone()
    with runner.incoming.lock(upload_id):
        if row is None:
            logger.warning("Removing unregistered incoming upload %s", upload_id)
            runner.incoming.remove(upload_id)
        elif row["content_id"] is not None:
            runner.incoming.remove(upload_id)
        elif row["job_status"] == "failed":
            runner.incoming.quarantine(upload_id)
        else:
            return 0
    return 1
