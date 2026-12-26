"""Documents: list, inspect, rename, put into or take out of folders, keep, delete, restore."""

from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import (
    RequestHeader, connection, library_errors, require_dev_api, transaction,
)
from paperlark.library import documents, folders, suggestions
from paperlark.pipeline.archive import read_original, read_preview
from paperlark.pipeline.types import ContentRef

router = APIRouter(prefix="/documents", dependencies=[Depends(require_dev_api)])
SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str | None = Field(default=None, min_length=1, max_length=255)
    # Photos only: moving into another month folder ("YYYY/YYYY-MM") corrects the date taken.
    path: str | None = Field(default=None, max_length=20)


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
    """Rename the document in all its folders, or move a photo to another month."""
    with library_errors("update a document"), transaction(request) as database:
        if body.path is not None:
            documents.move_photo(database, document_id, body.path)
        if body.filename is not None:
            documents.rename(database, document_id, body.filename)
        return documents.detail(database, document_id)


@router.put("/{document_id}/folders/{folder_id}")
def add_to_folder(
    request: Request, document_id: UUID, folder_id: UUID, _header: RequestHeader,
) -> dict[str, Any]:
    """The user puts the document into a folder; a media library item moves to the documents."""
    with library_errors("add a document to a folder"), transaction(request) as database:
        folders.get(database, folder_id)
        documents.put_in_folder(database, document_id, folder_id)
        return documents.detail(database, document_id)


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


@router.post("/{document_id}/keep")
def keep_document(request: Request, document_id: UUID, _header: RequestHeader) -> dict[str, Any]:
    """The user keeps the document in its library, e.g. a picture of a receipt as a photo."""
    with library_errors("keep a document"), transaction(request) as database:
        documents.confirm_library(database, document_id)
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
        row = database.execute(
            """
            SELECT id, sha256, archive_path, size_bytes, format, mime_type, kind, technical,
                   preview_path, captured_at
            FROM contents WHERE id = %s
            """,
            (document.content_id,),
        ).fetchone()
    assert row is not None
    return document, ContentRef(**row)


@router.get("/{document_id}/download")
def download(request: Request, document_id: UUID) -> Response:
    with library_errors("download a document"):
        document, content = content_of(request, document_id)
        try:
            data = read_original(request.app.state.settings.data_dir, content)
        except OSError:
            raise HTTPException(status_code=409, detail="Stored original is unavailable") from None
    return Response(data, media_type="application/octet-stream", headers={
        **SAFE_HEADERS,
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(document.filename)}",
    })


@router.get("/{document_id}/preview")
def preview(request: Request, document_id: UUID) -> Response:
    """The bounded JPEG or plain-text preview; written once per content, cacheable."""
    with library_errors("load a preview"):
        _document, content = content_of(request, document_id)
        if content.preview_path is None:
            raise HTTPException(status_code=404, detail="Preview is not available")
        if request.headers.get("if-none-match") == f'"{content.sha256}"':
            return Response(status_code=304)
        try:
            data, mime_type = read_preview(request.app.state.settings.data_dir, content)
        except OSError:
            raise HTTPException(status_code=409, detail="Stored preview is unavailable") from None
    return Response(data, media_type=mime_type, headers={
        **SAFE_HEADERS,
        "ETag": f'"{content.sha256}"',
        "Cache-Control": "private, max-age=31536000, immutable",
    })
