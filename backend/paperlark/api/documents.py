"""Documents: list, inspect, rename, put into or take out of folders, move between libraries,
delete, restore."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import (
    RequestHeader, connection, library_errors, require_dev_api, transaction,
)
from paperlark.api.files import download_response, preview_response
from paperlark.library import documents, folders, suggestions
from paperlark.pipeline import moves
from paperlark.pipeline.store import content_by_id
from paperlark.pipeline.types import ContentRef, Library

router = APIRouter(prefix="/documents", dependencies=[Depends(require_dev_api)])


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    # The user moves the document to the other library; its pipeline analyzes it anew.
    library: Literal["documents", "photos"] | None = None


@router.get("")
def list_documents(
    request: Request, open: bool = False, inbox: bool = False, trash: bool = False,
) -> list[dict[str, Any]]:
    """Open documents (with suggestions), the inbox, or the trash; folders list their own."""
    if sum((open, inbox, trash)) != 1:
        raise HTTPException(status_code=422, detail="Choose one of open, inbox, or trash")
    with library_errors("list documents"), connection(request) as database:
        if open:
            return suggestions.open_documents(database)
        if inbox:
            return documents.list_inbox(database)
        return documents.list_trash(database)


@router.get("/{document_id}")
def document_detail(request: Request, document_id: UUID) -> dict[str, Any]:
    with library_errors("load a document"), connection(request) as database:
        return documents.detail(database, document_id)


@router.patch("/{document_id}")
def update_document(
    request: Request, document_id: UUID, body: DocumentUpdate, _header: RequestHeader,
) -> dict[str, Any]:
    """Rename the document in all its folders, or move it to the other library."""
    with library_errors("update a document"), transaction(request) as database:
        if body.library is not None and body.library != documents.get(database, document_id).library:
            move(request, database, document_id, body.library)
        if body.filename is not None:
            documents.rename(database, document_id, body.filename)
        return documents.detail(database, document_id)


@router.put("/{document_id}/folders/{folder_id}")
def add_to_folder(
    request: Request, document_id: UUID, folder_id: UUID, _header: RequestHeader,
) -> dict[str, Any]:
    """The user puts the document into a folder; a photo leaves its folder.

    A folder of the other library moves the document there.
    """
    with library_errors("add a document to a folder"), transaction(request) as database:
        library = folders.get(database, folder_id).library
        if library == documents.get(database, document_id).library:
            documents.put_in_folder(database, document_id, folder_id)
        else:
            move(request, database, document_id, library, folder_id)
        return documents.detail(database, document_id)


def move(
    request: Request, database: Connection, document_id: UUID, library: Library,
    folder_id: UUID | None = None,
) -> None:
    moves.move(
        database, document_id, library, folder_id, request.app.state.settings.worker_max_attempts,
    )


@router.delete("/{document_id}/folders/{folder_id}")
def remove_from_folder(
    request: Request, document_id: UUID, folder_id: UUID, _header: RequestHeader,
    keep: bool = False,
) -> dict[str, Any]:
    """The user takes the document out; without other folders it goes to the trash, or with `keep` to the root."""
    with library_errors("remove a document from a folder"), transaction(request) as database:
        folders.get(database, folder_id)
        documents.reject(database, document_id, folder_id, keep)
        return documents.detail(database, document_id)


@router.delete("/{document_id}")
def delete_document(request: Request, document_id: UUID, _header: RequestHeader) -> dict[str, Any]:
    with library_errors("delete a document"), transaction(request) as database:
        documents.soft_delete(database, document_id)
        return documents.detail(database, document_id)


@router.post("/{document_id}/restore")
def restore_document(request: Request, document_id: UUID, _header: RequestHeader) -> dict[str, Any]:
    with library_errors("restore a document"), transaction(request) as database:
        documents.restore(database, document_id)
        return documents.detail(database, document_id)


def content_of(request: Request, document_id: UUID) -> tuple[documents.Document, ContentRef]:
    with connection(request) as database:
        document = documents.get(database, document_id, include_deleted=True)
        return document, content_by_id(database, document.content_id)


@router.get("/{document_id}/download")
def download(request: Request, document_id: UUID) -> Response:
    with library_errors("download a document"):
        document, content = content_of(request, document_id)
    return download_response(request, content, document.filename)


@router.get("/{document_id}/preview")
def preview(request: Request, document_id: UUID) -> Response:
    with library_errors("load a preview"):
        _document, content = content_of(request, document_id)
    return preview_response(request, content)
