"""What a sync client needs: a consistent snapshot, the changes after it, and their details."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Connection

from paperlark.api.access import RequestHeader, connection, library_errors, require_authenticated
from paperlark.library import changes, folders

router = APIRouter(dependencies=[Depends(require_authenticated)])

# The rows a sync client mirrors: a document with its content and the folders it is in
# (rejected and trashed memberships left out).
DOCUMENT_ROWS = """
    SELECT d.id, d.filename, d.library, d.revision, d.inbox, d.taken_on,
           d.deleted_at IS NOT NULL AS deleted, c.sha256, c.size_bytes,
           coalesce(json_agg(json_build_object(
               'folder_id', m.folder_id, 'filename', m.filename, 'kind', m.kind
           )) FILTER (WHERE m.folder_id IS NOT NULL), '[]') AS memberships
    FROM documents AS d
    JOIN contents AS c ON c.id = d.content_id
    LEFT JOIN memberships AS m
        ON m.document_id = d.id AND m.kind <> 'rejected' AND NOT m.trashed
    WHERE {where}
    GROUP BY d.id, c.sha256, c.size_bytes
    ORDER BY d.id
"""


def folder_rows(database: Connection, ids: set[UUID] | None = None) -> list[dict[str, Any]]:
    return [
        {
            "id": item.id, "library": item.library, "parent_id": item.parent_id,
            "name": item.name, "path": item.path,
        }
        for item in folders.all_folders(database)
        if ids is None or item.id in ids
    ]


@router.get("/snapshot")
def snapshot(request: Request) -> dict[str, Any]:
    """Folders and documents as of one change ID; continue with `/changes?since=`."""
    with library_errors("load the snapshot"), connection(request) as database:
        with database.transaction():
            database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            change = changes.latest(database)
            tree = folder_rows(database)
            rows = database.execute(DOCUMENT_ROWS.format(where="d.deleted_at IS NULL")).fetchall()
    return {"change": change, "folders": tree, "documents": rows}


@router.get("/changes")
def changes_since(
    request: Request, since: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> dict[str, Any]:
    with library_errors("load changes"), connection(request) as database:
        items = changes.since(database, since, limit)
    return {"changes": items, "next": items[-1]["id"] if items else since}


class DetailsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # One page of the change feed names at most this many.
    document_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    folder_ids: list[UUID] = Field(default_factory=list, max_length=1000)


# POST, since the IDs of a page of changes would not fit into a URL; it changes nothing.
@router.post("/sync/details")
def details(body: DetailsRequest, request: Request, _header: RequestHeader) -> dict[str, Any]:
    """The current rows of the documents and folders a page of changes named.

    Deleted documents come with `deleted: true`; a folder that is not returned was deleted.
    """
    with library_errors("load details"), connection(request) as database:
        with database.transaction():
            database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            rows = database.execute(
                DOCUMENT_ROWS.format(where="d.id = ANY(%s)"), (body.document_ids,),
            ).fetchall() if body.document_ids else []
            tree = folder_rows(database, set(body.folder_ids)) if body.folder_ids else []
    return {"documents": rows, "folders": tree}
