"""The user's folders, one tree per library: list, create, rename, describe, move, delete."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import (
    RequestHeader, connection, library_errors, require_authenticated, transaction,
)
from paperlark.api.errors import ApiError
from paperlark.api.paging import DEFAULT_LIMIT, Limit, position, respond
from paperlark.library import documents, folders, knowledge

router = APIRouter(prefix="/folders", dependencies=[Depends(require_authenticated)])
# Deleting a folder that would move more documents to the trash needs confirmation.
CONFIRM_ABOVE = 10


class FolderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    # Only for top-level folders (default documents); a subfolder belongs to its parent's library.
    library: Literal["documents", "photos"] | None = None
    parent_id: UUID | None = None
    description: str | None = Field(default=None, max_length=1000)


class FolderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: UUID | None = None
    description: str | None = Field(default=None, max_length=1000)


def present(
    folder: folders.Folder, counts: dict[UUID, int],
    profile: knowledge.Profile | None = None,
) -> dict[str, Any]:
    profile = profile or knowledge.Profile()
    return {
        "id": folder.id, "library": folder.library, "parent_id": folder.parent_id, "name": folder.name,
        "path": folder.path, "description": folder.description,
        "document_count": counts.get(folder.id, 0),
        # Learned from what the user filed by hand; shown to the matching model.
        "profile": {
            "partners": [list(item) for item in profile.partners],
            "document_types": [list(item) for item in profile.document_types],
            "tags": [list(item) for item in profile.tags],
        },
    }


@router.get("")
def list_folders(
    request: Request, library: Literal["documents", "photos"] | None = None,
) -> list[dict[str, Any]]:
    with library_errors("list folders"), connection(request) as database:
        counts = {
            row["folder_id"]: row["count"] for row in database.execute(
                """
                SELECT m.folder_id, count(*) AS count FROM memberships AS m
                JOIN documents AS d ON d.id = m.document_id
                WHERE m.kind <> 'rejected' AND NOT m.trashed AND d.deleted_at IS NULL
                GROUP BY m.folder_id
                """
            ).fetchall()
        }
        profiles = knowledge.profiles(database)
        return [
            present(folder, counts, profiles.get(folder.id))
            for folder in folders.all_folders(database, library)
        ]


@router.post("", status_code=201)
def create_folder(request: Request, body: FolderCreate, _header: RequestHeader) -> dict[str, Any]:
    with library_errors("create a folder"), transaction(request) as database:
        folder = folders.create(database, body.name, body.parent_id, body.description, body.library)
        return present(folder, {})


@router.patch("/{folder_id}")
def update_folder(
    request: Request, folder_id: UUID, body: FolderUpdate, _header: RequestHeader,
) -> dict[str, Any]:
    changes: dict[str, Any] = {
        field: getattr(body, field) for field in body.model_fields_set
    }
    if "name" in changes and changes["name"] is None:
        raise ApiError(422, "invalid_folder_name", "A folder needs a name")
    with library_errors("update a folder"), transaction(request) as database:
        folder = folders.update(database, folder_id, **changes)
        return present(folder, {})


@router.delete("/{folder_id}")
def delete_folder(
    request: Request, folder_id: UUID, _header: RequestHeader, confirm: bool = False,
) -> dict[str, Any]:
    """Delete a folder and its subfolders; documents found nowhere else go to the trash."""
    with library_errors("delete a folder"), transaction(request) as database:
        orphans = folders.orphaned_by_deletion(database, folder_id)
        if len(orphans) > CONFIRM_ABOVE and not confirm:
            raise ApiError(
                409, "confirm_trash", "Confirm moving these documents to the trash",
                documents=len(orphans),
            )
        trashed = folders.delete(database, folder_id)
        return {"deleted": str(folder_id), "trashed_documents": len(trashed)}


@router.get("/{folder_id}/documents")
def folder_documents(
    request: Request, folder_id: UUID, after: str | None = None, limit: Limit = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """A page of the folder's documents by name; pass `next` as `after` for the following page."""
    start = position(after)
    with library_errors("list documents"), connection(request) as database:
        folders.get(database, folder_id)
        return respond(documents.list_folder(database, folder_id, start, limit), limit)
