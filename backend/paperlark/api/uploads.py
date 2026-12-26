"""Uploads: receive files for background processing and report their progress."""

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg import Connection, Error
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from paperlark.api.access import RequestHeader, require_dev_api
from paperlark.intake import DocumentNotFound, IncompleteUpload, UploadTooLarge, store_upload
from paperlark.jobs.kinds import PROCESS_UPLOAD
from paperlark.jobs.queue import JobQueue
from paperlark.pipeline.archive import read_preview
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.store import content_ref
from paperlark.pipeline.types import (
    PrerequisiteMissing, StaleRun, StepError, Upload, UploadNotFound,
)

router = APIRouter(prefix="/uploads", dependencies=[Depends(require_dev_api)])
logger = logging.getLogger(__name__)
DATABASE_ERRORS = (Error, PoolTimeout)


def runner(request: Request) -> Runner:
    state = request.app.state
    return Runner(state.pool, state.settings, getattr(state, "models", None))


def database_unavailable(message: str, *args: object) -> HTTPException:
    logger.exception(message, *args)
    return HTTPException(status_code=503, detail="Upload database is unavailable")


@router.post("", status_code=201)
async def upload(
    request: Request,
    _request_header: RequestHeader,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    library: Literal["documents", "photos"] | None = None,
    folder: Annotated[str | None, Query(min_length=1, max_length=1000)] = None,
    inbox: bool = False,
    document_id: UUID | None = None,
    expected_revision: Annotated[int | None, Query(ge=1)] = None,
    modified_at: datetime | None = None,
) -> dict[str, object]:
    """Accept a file and queue it for processing.

    New files name their `library` and go to `folder` (created if missing), to
    the root without a folder, or with `inbox` to the inbox: then Paperlark
    names and files them. With `document_id` and `expected_revision` the upload
    replaces that document's content and keeps its name and folders.
    `modified_at` is when the client last changed the file, in its local time
    (an offset is ignored); photos without a capture date in their bytes are
    dated by it.
    """
    if not filename.strip():
        raise HTTPException(status_code=422, detail="Filename must not be blank")
    if (document_id is None) != (expected_revision is None):
        raise HTTPException(
            status_code=422, detail="document_id and expected_revision belong together",
        )
    if (library is None) == (document_id is None) or (document_id is not None and inbox):
        raise HTTPException(
            status_code=422, detail="New uploads need a library; updates keep theirs",
        )
    if folder is not None and (library != "documents" or inbox):
        raise HTTPException(
            status_code=422, detail="Only documents outside the inbox go into a folder",
        )
    mime_type = request.headers.get("content-type")
    if mime_type is not None and len(mime_type) > 255:
        raise HTTPException(status_code=422, detail="Content-Type is too long")
    settings = request.app.state.settings
    expected_size = None
    if "content-length" in request.headers:
        try:
            expected_size = int(request.headers["content-length"])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length") from None
        if expected_size < 0:
            raise HTTPException(status_code=400, detail="Invalid Content-Length")
        if expected_size > settings.pipeline_upload_max_bytes:
            raise HTTPException(status_code=413, detail="Upload exceeds the configured size limit")
    pipeline = runner(request)
    queue = JobQueue(request.app.state.pool, settings.worker_lease_seconds, settings.worker_max_attempts)

    def enqueue(connection: Connection, upload: Upload) -> None:
        queue.enqueue(
            PROCESS_UPLOAD, {"upload_id": str(upload.id)}, job_id=upload.id,
            connection=connection,
        )

    try:
        received = await store_upload(
            pipeline.incoming, pipeline.store, filename, mime_type, request.stream(),
            settings.pipeline_upload_max_bytes, expected_size, document_id, expected_revision,
            library, folder.strip("/") if folder else None, inbox, enqueue,
            client_modified_at=modified_at.replace(tzinfo=None) if modified_at else None,
        )
        return await run_in_threadpool(pipeline.describe, received.id)
    except DocumentNotFound:
        raise HTTPException(status_code=404, detail="Document not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not persist upload") from None
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except IncompleteUpload as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ClientDisconnect:
        logger.warning("Upload interrupted")
        raise HTTPException(status_code=400, detail="Upload interrupted") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except OSError:
        logger.exception("Could not receive upload")
        raise HTTPException(status_code=500, detail="Could not receive upload") from None


@router.get("/{upload_id}")
def upload_status(request: Request, upload_id: UUID) -> dict[str, Any]:
    try:
        return runner(request).describe(upload_id)
    except UploadNotFound:
        raise HTTPException(status_code=404, detail="Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not load upload %s", upload_id) from None
    except (OSError, ValueError):
        logger.exception("Could not validate upload %s", upload_id)
        raise HTTPException(status_code=409, detail="Stored upload is unavailable or invalid") from None


@router.get("/{upload_id}/preview")
def preview(request: Request, upload_id: UUID) -> Response:
    """The bounded JPEG or plain-text preview of the upload's bytes from step 4."""
    pipeline = runner(request)
    try:
        pipeline.store.get(upload_id)
        with pipeline.store.connection() as connection:
            content = content_ref(connection, upload_id)
        if content is None or content.preview_path is None:
            raise HTTPException(status_code=404, detail="Preview is not available")
        if request.headers.get("if-none-match") == f'"{content.sha256}"':
            return Response(status_code=304)
        data, mime_type = read_preview(request.app.state.settings.data_dir, content)
    except UploadNotFound:
        raise HTTPException(status_code=404, detail="Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not load preview for %s", upload_id) from None
    except (OSError, ValueError):
        logger.exception("Could not read preview for %s", upload_id)
        raise HTTPException(status_code=409, detail="Stored preview is unavailable or invalid") from None
    return Response(data, media_type=mime_type, headers={
        # Previews are written once per hash and never change for an upload.
        "ETag": f'"{content.sha256}"',
        "Cache-Control": "private, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.post("/{upload_id}/steps/{step}")
def run_step(
    request: Request, upload_id: UUID, step: str, _request_header: RequestHeader,
) -> dict[str, Any]:
    """Run one step by hand; for development until the worker covers everything."""
    pipeline = runner(request)
    if step not in pipeline.steps:
        raise HTTPException(status_code=404, detail="Pipeline step not found")
    try:
        return pipeline.run(upload_id, step)
    except UploadNotFound:
        raise HTTPException(status_code=404, detail="Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not persist step %s for %s", step, upload_id) from None
    except PrerequisiteMissing as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except StepError as exc:
        logger.exception("Step %s failed for upload %s", step, upload_id)
        raise HTTPException(status_code=409, detail=exc.run.message or "Step failed") from None
    except (OSError, ValueError, StaleRun):
        logger.exception("Step %s failed for upload %s", step, upload_id)
        raise HTTPException(status_code=409, detail="Stored upload is unavailable or invalid") from None
