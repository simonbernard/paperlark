"""What a sync client needs: a consistent snapshot and the changes after it."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from paperlark.api.access import connection, library_errors, require_dev_api
from paperlark.library import changes, documents, folders

router = APIRouter(dependencies=[Depends(require_dev_api)])


@router.get("/snapshot")
def snapshot(request: Request) -> dict[str, Any]:
    """Folders and documents as of one change ID; continue with `/changes?since=`."""
    with library_errors("load the snapshot"), connection(request) as database:
        with database.transaction():
            database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            change = changes.latest(database)
            tree = folders.all_folders(database)
            rows = database.execute(
                """
                SELECT d.id, d.filename, d.library, d.revision, d.inbox, d.taken_on,
                       c.sha256, c.size_bytes,
                       coalesce(json_agg(json_build_object(
                           'folder_id', m.folder_id, 'filename', m.filename, 'kind', m.kind
                       )) FILTER (WHERE m.folder_id IS NOT NULL), '[]') AS memberships
                FROM documents AS d
                JOIN contents AS c ON c.id = d.content_id
                LEFT JOIN memberships AS m
                    ON m.document_id = d.id AND m.kind <> 'rejected' AND NOT m.trashed
                WHERE d.deleted_at IS NULL
                GROUP BY d.id, c.sha256, c.size_bytes
                ORDER BY d.id
                """
            ).fetchall()
    return {
        "change": change,
        "folders": [
            {"id": item.id, "parent_id": item.parent_id, "name": item.name, "path": item.path}
            for item in tree
        ],
        "documents": [
            {**row, "path": documents.photo_path(row["taken_on"]) if row["taken_on"] else None}
            for row in rows
        ],
    }


@router.get("/changes")
def changes_since(
    request: Request, since: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> dict[str, Any]:
    with library_errors("load changes"), connection(request) as database:
        items = changes.since(database, since, limit)
    return {"changes": items, "next": items[-1]["id"] if items else since}
