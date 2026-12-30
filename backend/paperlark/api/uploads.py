"""Uploads: receive files for background processing and report their progress."""

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from psycopg import Connection, Error
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from paperlark.api.access import RequestHeader, require_authenticated, tenant_pool
from paperlark.api.errors import ApiError, from_exception
from paperlark.api.files import preview_response
from paperlark.jobs.fence import StaleRun
from paperlark.jobs.kinds import PROCESS_UPLOAD, UPLOAD_PRIORITY
from paperlark.jobs.queue import JobQueue
from paperlark.library.documents import DocumentNotFound, RevisionConflict
from paperlark.library.folders import FolderNotFound
from paperlark.pipeline.intake import IncompleteUpload, UploadRequest, UploadTooLarge, store_upload
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.store import content_ref
from paperlark.pipeline.types import (
    PrerequisiteMissing, StepError, StepNotFound, Upload, UploadNotFound, UploadTarget,
)

router = APIRouter(prefix="/uploads", dependencies=[Depends(require_authenticated)])
logger = logging.getLogger(__name__)
DATABASE_ERRORS = (Error, PoolTimeout)


def runner(request: Request) -> Runner:
    state = request.app.state
    return Runner(tenant_pool(request), state.settings, getattr(state, "models", None))


def database_unavailable(message: str, *args: object) -> ApiError:
    logger.exception(message, *args)
    return ApiError(503, "database_unavailable", "Upload database is unavailable")


def content_length(request: Request, limit: int) -> int | None:
    if "content-length" not in request.headers:
        return None
    try:
        size = int(request.headers["content-length"])
    except ValueError:
        raise ApiError(400, "invalid_content_length", "Invalid Content-Length") from None
    if size < 0:
        raise ApiError(400, "invalid_content_length", "Invalid Content-Length")
    if size > limit:
        raise ApiError(413, "upload_too_large", "Upload exceeds the configured size limit", max_bytes=limit)
    return size


@router.get("")
def unfinished_uploads(request: Request) -> list[dict[str, Any]]:
    """Uploads still being processed, and failed ones that were not dismissed."""
    pipeline = runner(request)
    try:
        return [pipeline.describe(upload_id) for upload_id in pipeline.store.unfinished()]
    except DATABASE_ERRORS:
        raise database_unavailable("Could not list uploads") from None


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

    New files name their `library`, whose pipeline processes them, and go to an
    existing `folder` of it, or without one to the root; with `inbox`, Paperlark
    names and files documents and puts photos into the date folder of the day
    they were taken. The media library takes
    images only. With `document_id` and `expected_revision` the upload replaces
    that document's content and keeps its name and folders; a document in the
    trash is restored, one that changed meanwhile refuses it with 409.
    `modified_at` is when the client last changed the file, in its local time
    (an offset is ignored); photos without a capture date in their bytes are
    dated by it.
    """
    settings = request.app.state.settings
    received = UploadRequest(
        filename=filename,
        target=UploadTarget(
            library=library, folder_path=folder.strip("/") if folder else None, inbox=inbox,
            document_id=document_id, expected_revision=expected_revision,
        ),
        mime_type=request.headers.get("content-type"),
        client_modified_at=modified_at.replace(tzinfo=None) if modified_at else None,
    )
    expected_size = content_length(request, settings.pipeline_upload_max_bytes)
    pipeline = runner(request)
    queue = JobQueue(pipeline.store.pool, settings.worker_lease_seconds, settings.worker_max_attempts)

    def enqueue(connection: Connection, upload: Upload) -> None:
        queue.enqueue(
            PROCESS_UPLOAD, {"upload_id": str(upload.id)}, job_id=upload.id,
            connection=connection, priority=UPLOAD_PRIORITY,
        )

    try:
        stored = await store_upload(
            pipeline.incoming, pipeline.store, received, request.stream(),
            settings.pipeline_upload_max_bytes, expected_size, enqueue,
        )
        return await run_in_threadpool(pipeline.describe, stored.id)
    except DocumentNotFound:
        raise ApiError(404, "document_not_found", "Document not found") from None
    except FolderNotFound:
        raise ApiError(404, "folder_not_found", "Folder not found") from None
    except RevisionConflict as exc:
        raise from_exception(409, exc, "revision_conflict") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not persist upload") from None
    except UploadTooLarge as exc:
        raise from_exception(413, exc, "upload_too_large") from None
    except IncompleteUpload as exc:
        raise from_exception(400, exc, "incomplete_upload") from None
    except ClientDisconnect:
        logger.warning("Upload interrupted")
        raise ApiError(400, "upload_interrupted", "Upload interrupted") from None
    except ValueError as exc:
        raise from_exception(422, exc, "invalid_request") from None
    except OSError:
        logger.exception("Could not receive upload")
        raise ApiError(500, "upload_failed", "Could not receive upload") from None


@router.get("/{upload_id}")
def upload_status(request: Request, upload_id: UUID) -> dict[str, Any]:
    try:
        return runner(request).describe(upload_id)
    except UploadNotFound:
        raise ApiError(404, "upload_not_found", "Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not load upload %s", upload_id) from None
    except ValueError:
        logger.exception("Could not read the stored results of upload %s", upload_id)
        raise ApiError(409, "upload_results_invalid", "Stored upload results are invalid") from None


@router.post("/{upload_id}/dismiss", status_code=204)
def dismiss(request: Request, upload_id: UUID, _request_header: RequestHeader) -> None:
    """Hide a failed upload from the list of unfinished ones."""
    try:
        dismissed = runner(request).store.dismiss(upload_id)
    except UploadNotFound:
        raise ApiError(404, "upload_not_found", "Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not dismiss upload %s", upload_id) from None
    if not dismissed:
        raise ApiError(409, "upload_not_failed", "Only failed uploads can be dismissed")


@router.get("/{upload_id}/preview")
def preview(request: Request, upload_id: UUID) -> Response:
    """The preview of the upload's bytes from the technical step."""
    pipeline = runner(request)
    try:
        pipeline.store.get(upload_id)
        with pipeline.store.connection() as connection:
            content = content_ref(connection, upload_id)
    except UploadNotFound:
        raise ApiError(404, "upload_not_found", "Upload not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not load preview for %s", upload_id) from None
    return preview_response(request, content)


@router.post("/{upload_id}/steps/{step}")
def run_step(
    request: Request, upload_id: UUID, step: str, _request_header: RequestHeader,
) -> dict[str, Any]:
    """Run one step by hand, again if it already ran; for development and inspection."""
    pipeline = runner(request)
    try:
        return pipeline.run(upload_id, step)
    except UploadNotFound:
        raise ApiError(404, "upload_not_found", "Upload not found") from None
    except StepNotFound:
        raise ApiError(404, "step_not_found", "Pipeline step not found") from None
    except DATABASE_ERRORS:
        raise database_unavailable("Could not persist step %s for %s", step, upload_id) from None
    except PrerequisiteMissing as exc:
        raise from_exception(409, exc, "prerequisite_missing") from None
    except StepError as exc:
        logger.exception("Step %s failed for upload %s", step, upload_id)
        raise ApiError(
            409, exc.run.error_code or "step_failed", exc.run.message or "Step failed",
        ) from None
    except (OSError, ValueError, StaleRun):
        logger.exception("Step %s failed for upload %s", step, upload_id)
        raise ApiError(409, "stored_file_unavailable", "Stored upload is unavailable or invalid") from None
