"""The library job: bring every stale document up to date with the folders.

Any library change requests this job (`changes.record`); requests while it
runs lead to exactly one more run. Without stale documents it calls no model.
"""

from __future__ import annotations

from typing import Any

from psycopg_pool import ConnectionPool

from paperlark.core.config import Settings
from paperlark.library import documents, knowledge, matching
from paperlark.pipeline.models import ModelClient


def match_library(
    pool: ConnectionPool, models: ModelClient, settings: Settings,
    fence: matching.Fence | None = None,
) -> dict[str, Any]:
    with pool.connection(timeout=5) as connection:
        stale = knowledge.stale(connection, knowledge.load(connection))
    matched = outdated = 0
    for document_id in stale:
        try:
            result = matching.match_document(pool, models, settings, document_id, fence)
        except documents.DocumentNotFound:
            continue
        if result["outdated"]:
            outdated += 1
        else:
            matched += 1
    return {"stale": len(stale), "matched": matched, "outdated": outdated}
