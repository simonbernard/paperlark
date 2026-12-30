"""Durable upload intake: stream to disk, publish atomically, then register the receipt.

Blocking file operations run in a thread so a large upload does not stall the
event loop. A receipt exists only for completely received bytes; an update of
a document that is gone or changed meanwhile, or a target folder that does not
exist, is refused before anything is registered (an update of a document in the
trash restores it). Uploads create no folders but a photo's date folder.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from psycopg import Connection, Error
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from paperlark.core.errors import InvalidInput, UserError
from paperlark.core.storage import sync_directory
from paperlark.library import documents, folders
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.store import PipelineStore, Row
from paperlark.pipeline.types import Upload, UploadTarget

logger = logging.getLogger(__name__)


class UploadTooLarge(UserError, ValueError):
    code = "upload_too_large"


class IncompleteUpload(UserError, ValueError):
    code = "incomplete_upload"


@dataclass(frozen=True)
class UploadRequest:
    """What the client sends besides the bytes."""

    filename: str
    target: UploadTarget
    mime_type: str | None = None
    client_modified_at: datetime | None = None

    def validate(self) -> None:
        if not 1 <= len(self.filename) <= 255 or not self.filename.strip():
            raise InvalidInput("Filename must be 1 to 255 characters and not blank", "invalid_file_name")
        if self.mime_type is not None and len(self.mime_type) > 255:
            raise InvalidInput("Content-Type is too long", "invalid_content_type")
        self.target.validate()


def create_directory(root: Path, upload_id: UUID) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    sync_directory(root.parent)
    directory = root / str(upload_id)
    directory.mkdir(mode=0o700)
    return directory


def finish(stream: BinaryIO, part: Path, source: Path) -> None:
    stream.flush()
    os.fsync(stream.fileno())
    stream.close()
    part.rename(source)
    sync_directory(source.parent)
    sync_directory(source.parent.parent)


def discard(directory: Path) -> None:
    for name in ("source.part", "source"):
        (directory / name).unlink(missing_ok=True)
    directory.rmdir()


async def store_upload(
    incoming: Incoming,
    store: PipelineStore,
    request: UploadRequest,
    chunks: AsyncIterable[bytes],
    max_bytes: int,
    expected_size: int | None = None,
    on_create: Callable[[Connection[Row], Upload], None] | None = None,
) -> Upload:
    """Store the bytes durably, then register the receipt; `on_create` joins that transaction.

    If registering fails – refused or a database error – the bytes are removed:
    the client got an error and sends them again.
    """
    request.validate()
    upload_id = uuid4()
    directory = await run_in_threadpool(create_directory, incoming.root, upload_id)
    part = directory / "source.part"
    registered = False
    try:
        size = 0
        stream = await run_in_threadpool(part.open, "xb")
        try:
            async for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise UploadTooLarge("Upload exceeds the configured size limit", max_bytes=max_bytes)
                await run_in_threadpool(stream.write, chunk)
            if expected_size is not None and size != expected_size:
                raise IncompleteUpload("Upload size does not match Content-Length")
            upload = Upload(
                id=upload_id, source=directory / "source",
                original_filename=request.filename, size_bytes=size,
                declared_mime_type=request.mime_type, target=request.target,
                client_modified_at=request.client_modified_at,
            )
            await run_in_threadpool(finish, stream, part, upload.source)
        finally:
            stream.close()
        await run_in_threadpool(incoming.verify, upload)

        def register(connection: Connection[Row]) -> None:
            target = upload.target
            if target.document_id is not None and target.expected_revision is not None:
                documents.check_revision(connection, target.document_id, target.expected_revision)
            if target.folder_path is not None:
                assert target.library is not None
                folders.at_path(connection, target.library, target.folder_path)
            if on_create is not None:
                on_create(connection, upload)

        try:
            await run_in_threadpool(store.create_upload, upload, register)
        except (Error, PoolTimeout):
            logger.exception("Could not register completed upload %s", upload.id)
            raise
        registered = True
        return upload
    finally:
        if not registered:
            await run_in_threadpool(discard, directory)
