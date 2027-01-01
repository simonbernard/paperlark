"""Documents: list, inspect, rename, move into a folder, the root, the inbox, or the other
library, delete, restore."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import (
    RequestHeader, connection, library_errors, require_authenticated, transaction,
)
from paperlark.api.errors import ApiError
from paperlark.api.files import download_response, preview_response
from paperlark.api.paging import DEFAULT_LIMIT, Limit, position, respond
from paperlark.library import documents, folders, suggestions
from paperlark.pipeline import moves
from paperlark.pipeline.store import content_by_id
from paperlark.pipeline.types import ContentRef, Library

router = APIRouter(prefix="/documents", dependencies=[Depends(require_authenticated)])


def detail(database: Connection, document_id: UUID) -> dict[str, Any]:
    """The document with the folders suggested for it, shown while nobody has decided."""
    return {
        **documents.detail(database, document_id),
        "suggestions": suggestions.visible(database, [document_id]).get(document_id, []),
    }


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    # Its new place; given as null, the root.
    folder_id: UUID | None = None
    # The user moves the document to the other library; its pipeline analyzes it anew. Without
    # `folder_id` a photo goes into its date folder, a document into the root.
    library: Literal["documents", "photos"] | None = None
    # True: through the inbox again, Paperlark names and sorts it anew; false: out of it into
    # the root.
    inbox: bool | None = None


@router.get("")
def list_documents(
    request: Request, open: bool = False, inbox: bool = False, trash: bool = False,
    library: Literal["documents", "photos"] | None = None, after: str | None = None,
    limit: Limit = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """A page of open documents (with suggestions), the inbox, or the trash; folders list their own.

    `library` limits the inbox and the trash to one library; pass `next` as `after` for the
    following page.
    """
    if sum((open, inbox, trash)) != 1:
        raise ApiError(422, "invalid_request", "Choose one of open, inbox, or trash")
    start = position(after)
    with library_errors("list documents"), connection(request) as database:
        if open:
            rows = suggestions.open_documents(database, start, limit)
        elif inbox:
            rows = documents.list_inbox(database, library, start, limit)
        else:
            rows = documents.list_trash(database, library, start, limit)
    return respond(rows, limit)


@router.get("/{document_id}")
def document_detail(request: Request, document_id: UUID) -> dict[str, Any]:
    with library_errors("load a document"), connection(request) as database:
        return detail(database, document_id)


@router.patch("/{document_id}")
def update_document(
    request: Request, document_id: UUID, body: DocumentUpdate, _header: RequestHeader,
) -> dict[str, Any]:
    """Move the document and rename it, in one call: into a folder or the root, to the other
    library, or into the inbox or out of it. A taken name gets " (2)" in its new place."""
    given = body.model_fields_set
    with library_errors("update a document"), transaction(request) as database:
        document = documents.get(database, document_id)
        target = body.folder_id if "folder_id" in given else document.folder_id
        library = body.library or (
            folders.get(database, target).library if target is not None else document.library
        )
        if library != document.library:
            move(request, database, document_id, library, target if "folder_id" in given else None,
                 into_date_folder="folder_id" not in given)
        elif "folder_id" in given:
            documents.place(database, document_id, body.folder_id)
        if body.inbox is True:
            documents.send_to_inbox(database, document_id)
        elif body.inbox is False:
            documents.leave_inbox(database, document_id)
        if body.filename is not None:
            documents.rename(database, document_id, body.filename)
        return detail(database, document_id)


@router.put("/{document_id}/folders/{folder_id}")
def add_to_folder(
    request: Request, document_id: UUID, folder_id: UUID, _header: RequestHeader,
) -> dict[str, Any]:
    """The user moves the document into a folder; one of the other library moves it there."""
    with library_errors("move a document"), transaction(request) as database:
        library = folders.get(database, folder_id).library
        if library == documents.get(database, document_id).library:
            documents.place(database, document_id, folder_id)
        else:
            move(request, database, document_id, library, folder_id)
        return detail(database, document_id)


def move(
    request: Request, database: Connection, document_id: UUID, library: Library,
    folder_id: UUID | None = None, into_date_folder: bool = False,
) -> None:
    moves.move(
        database, document_id, library, folder_id, request.app.state.settings.worker_max_attempts,
        into_date_folder,
    )


@router.delete("/{document_id}/folders/{folder_id}")
def remove_from_folder(
    request: Request, document_id: UUID, folder_id: UUID, _header: RequestHeader,
) -> dict[str, Any]:
    """The user says the document does not belong into the folder, e.g. rejecting a
    suggestion: if it is there, it goes to the root. It is never trashed this way."""
    with library_errors("take a document out of a folder"), transaction(request) as database:
        documents.take_out(database, document_id, folder_id)
        return detail(database, document_id)


@router.delete("/{document_id}")
def delete_document(request: Request, document_id: UUID, _header: RequestHeader) -> dict[str, Any]:
    with library_errors("delete a document"), transaction(request) as database:
        documents.soft_delete(database, document_id)
        return detail(database, document_id)


@router.post("/{document_id}/restore")
def restore_document(request: Request, document_id: UUID, _header: RequestHeader) -> dict[str, Any]:
    with library_errors("restore a document"), transaction(request) as database:
        documents.restore(database, document_id)
        return detail(database, document_id)


def content_of(request: Request, document_id: UUID) -> tuple[documents.Document, ContentRef]:
    with connection(request) as database:
        document = documents.get(database, document_id, include_deleted=True)
        return document, content_by_id(database, document.content_id)


@router.get("/{document_id}/text")
def document_text(request: Request, document_id: UUID) -> list[dict[str, Any]]:
    """What the current analysis read, page by page."""
    with library_errors("load a document's text"), connection(request) as database:
        return documents.pages(database, document_id)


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
