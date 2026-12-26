"""Durable upload intake: stream to disk, publish atomically, then register the receipt."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterable, Callable
from datetime import datetime
from uuid import UUID, uuid4

from psycopg import Connection, Error
from psycopg.errors import ForeignKeyViolation
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from paperlark.core.storage import sync_directory
from paperlark.pipeline.incoming import Incoming
from paperlark.library.folders import valid_path
from paperlark.pipeline.steps.receive import ReceiveSource, check_source
from paperlark.pipeline.store import PipelineStore, Row
from paperlark.pipeline.types import Library, StepRun, Upload

logger = logging.getLogger(__name__)


class UploadTooLarge(ValueError):
    pass


class IncompleteUpload(ValueError):
    pass


class DocumentNotFound(LookupError):
    pass


async def store_upload(
    incoming: Incoming,
    store: PipelineStore,
    filename: str,
    mime_type: str | None,
    chunks: AsyncIterable[bytes],
    max_bytes: int,
    expected_size: int | None = None,
    document_id: UUID | None = None,
    expected_revision: int | None = None,
    library: Library | None = None,
    folder_path: str | None = None,
    inbox: bool = False,
    on_create: Callable[[Connection[Row], Upload], None] | None = None,
    *, client_modified_at: datetime | None = None,
) -> Upload:
    """Store the bytes durably, then register the receipt; `on_create` joins that transaction."""
    if not 1 <= len(filename) <= 255 or not filename.strip():
        raise ValueError("Invalid filename")
    if mime_type is not None and len(mime_type) > 255:
        raise ValueError("Invalid MIME type")
    if (document_id is None) != (expected_revision is None) or (expected_revision or 1) < 1:
        raise ValueError("Updates require a document ID and a positive expected revision")
    if (library is None) == (document_id is None) or (document_id is not None and inbox):
        raise ValueError("New uploads name their library; updates keep theirs")
    if folder_path is not None and (
        library != "documents" or inbox or not valid_path(folder_path)
    ):
        raise ValueError("Invalid target folder")
    upload_id = uuid4()
    root = incoming.root
    root.mkdir(parents=True, exist_ok=True)
    sync_directory(root.parent)
    directory = root / str(upload_id)
    directory.mkdir(mode=0o700)
    published = False
    try:
        size = 0
        with (directory / "source.part").open("xb") as stream:
            async for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise UploadTooLarge("Upload exceeds the configured size limit")
                stream.write(chunk)
            if expected_size is not None and size != expected_size:
                raise IncompleteUpload("Upload size does not match Content-Length")
            stream.flush()
            os.fsync(stream.fileno())

        upload = Upload(
            id=upload_id, source=directory / "source", original_filename=filename,
            size_bytes=size, declared_mime_type=mime_type, document_id=document_id,
            expected_revision=expected_revision, library=library,
            folder_path=folder_path, inbox=inbox, client_modified_at=client_modified_at,
        )
        (directory / "source.part").rename(upload.source)
        sync_directory(directory)
        sync_directory(root)
        published = True
        check_source(upload)
        try:
            await run_in_threadpool(
                store.create_upload, upload, StepRun(ReceiveSource.name, "succeeded"),
                (lambda connection: on_create(connection, upload)) if on_create else None,
            )
        except ForeignKeyViolation:
            # A rejected update is no outage: nothing refers to these bytes.
            published = False
            raise DocumentNotFound("Document not found") from None
        except (Error, PoolTimeout):
            logger.exception("Could not register completed upload %s; original retained", upload_id)
            raise
        return upload
    finally:
        if not published:
            for name in ("source.part", "source"):
                (directory / name).unlink(missing_ok=True)
            directory.rmdir()
