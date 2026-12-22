import logging
from dataclasses import replace
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Error
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from paperlark.core.languages import LANGUAGES
from paperlark.pipeline.ingest import pipeline_steps
from paperlark.pipeline.repository import UploadRepository
from paperlark.pipeline.uploads import (
    IncompleteUpload,
    UploadRejected,
    UploadTooLarge,
    describe_upload,
    load_upload,
    load_step,
    run_upload_step,
    store_upload,
)

router = APIRouter(prefix="/pipeline")
logger = logging.getLogger(__name__)
TestRequest = Annotated[Literal["1"], Header(alias="X-Paperlark-Pipeline")]


def require_enabled(request: Request) -> None:
    if not request.app.state.settings.pipeline_tester_enabled:
        raise HTTPException(status_code=404, detail="Pipeline tester is disabled")


@router.get("")
def pipeline_settings(request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    return {
        "enabled": settings.pipeline_tester_enabled,
        "max_upload_bytes": settings.pipeline_upload_max_bytes,
    }


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["de", "en"]
    profile: str = Field(default="", max_length=4000)


@router.get("/settings")
def filing_settings(request: Request) -> dict[str, Any]:
    require_enabled(request)
    try:
        saved = UploadRepository(request.app.state.pool).settings()
    except (Error, PoolTimeout):
        logger.exception("Could not load settings")
        raise HTTPException(status_code=503, detail="Settings database is unavailable") from None
    return {
        "settings": saved or {"language": "de", "profile": "", "updated_at": None},
        "saved": saved is not None,
        "languages": list(LANGUAGES),
    }


@router.put("/settings")
def update_filing_settings(
    request: Request, body: SettingsUpdate, _test_request: TestRequest
) -> dict[str, Any]:
    require_enabled(request)
    try:
        UploadRepository(request.app.state.pool).save_settings(body.language, body.profile)
    except (Error, PoolTimeout):
        logger.exception("Could not save settings")
        raise HTTPException(status_code=503, detail="Settings database is unavailable") from None
    return filing_settings(request)


@router.post("/uploads", status_code=201)
async def upload(
    request: Request,
    _test_request: TestRequest,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
) -> dict[str, object]:
    require_enabled(request)
    if not filename.strip():
        raise HTTPException(status_code=422, detail="Filename must not be blank")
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
    root = settings.data_dir / "uploads"
    repository = UploadRepository(request.app.state.pool)
    try:
        receipt = await store_upload(
            root, repository, filename, mime_type, request.stream(),
            settings.pipeline_upload_max_bytes, expected_size,
        )
        return await run_in_threadpool(describe_upload, root, receipt, repository)
    except (Error, PoolTimeout):
        logger.exception("Could not persist pipeline upload")
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except UploadTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except IncompleteUpload as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except ClientDisconnect:
        logger.warning("Pipeline upload interrupted")
        raise HTTPException(status_code=400, detail="Upload interrupted") from None
    except (OSError, ValueError):
        logger.exception("Could not receive pipeline upload")
        raise HTTPException(status_code=500, detail="Could not receive upload") from None


@router.get("/uploads/{upload_id}")
def upload_status(request: Request, upload_id: UUID) -> dict[str, object]:
    require_enabled(request)
    root = request.app.state.settings.data_dir / "uploads"
    repository = UploadRepository(request.app.state.pool)
    try:
        receipt = load_upload(repository, upload_id)
    except (Error, PoolTimeout):
        logger.exception("Could not load pipeline upload %s", upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Upload not found") from None
    except (OSError, ValueError):
        logger.exception("Could not load pipeline upload %s", upload_id)
        raise HTTPException(status_code=500, detail="Could not load upload") from None
    try:
        return describe_upload(root, receipt, repository)
    except (Error, PoolTimeout):
        logger.exception("Could not load pipeline state %s", upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except (OSError, ValueError):
        logger.exception("Could not validate pipeline upload %s", upload_id)
        raise HTTPException(status_code=409, detail="Stored upload is unavailable or invalid") from None


@router.get("/uploads/{upload_id}/preview")
def upload_preview(request: Request, upload_id: UUID) -> Response:
    require_enabled(request)
    from paperlark.pipeline.technical import read_preview

    repository = UploadRepository(request.app.state.pool)
    try:
        load_upload(repository, upload_id)
        original = load_step(repository, upload_id, "hash_and_store_original")
        technical = load_step(repository, upload_id, "extract_technical_data")
        if original is None or technical is None or technical.status != "succeeded":
            raise HTTPException(status_code=404, detail="Preview is not available")
        content, mime_type = read_preview(
            request.app.state.settings.data_dir, original, technical,
        )
    except (Error, PoolTimeout):
        logger.exception("Could not load preview state for %s", upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Preview is not available") from None
    except (OSError, ValueError):
        logger.exception("Could not read preview for %s", upload_id)
        raise HTTPException(status_code=409, detail="Stored preview is unavailable or invalid") from None
    return Response(content, media_type=mime_type, headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "no-store",
    })


@router.get("/uploads/{upload_id}/content")
def upload_content(request: Request, upload_id: UUID) -> list[dict[str, Any]]:
    require_enabled(request)
    repository = UploadRepository(request.app.state.pool)
    try:
        repository.get(upload_id)
        return repository.content_pages(upload_id)
    except (Error, PoolTimeout):
        logger.exception("Could not load content for %s", upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Upload not found") from None


@router.get("/search")
def search(
    request: Request, q: Annotated[str, Query(min_length=1, max_length=500)],
) -> list[dict[str, Any]]:
    """Semantic test search over the embedded chunks of all uploads."""
    require_enabled(request)
    if not q.strip():
        raise HTTPException(status_code=422, detail="Query must not be blank")
    from paperlark.pipeline.embeddings import query_vector

    settings = request.app.state.settings
    try:
        vector = query_vector(settings, q)
    except (OSError, ValueError):
        logger.exception("Could not embed search query")
        raise HTTPException(status_code=502, detail="Embedding model is unavailable") from None
    try:
        return UploadRepository(request.app.state.pool).search_chunks(
            vector, settings.embedding_model, 10,
        )
    except (Error, PoolTimeout):
        logger.exception("Could not search chunks")
        raise HTTPException(status_code=503, detail="Search database is unavailable") from None


@router.post("/uploads/{upload_id}/steps/{step}")
def run_step(
    request: Request, upload_id: UUID, step: str, _test_request: TestRequest
) -> dict[str, object]:
    require_enabled(request)
    if step not in {handler.__name__ for handler in pipeline_steps()}:
        raise HTTPException(status_code=404, detail="Pipeline step not found")
    root = request.app.state.settings.data_dir / "uploads"
    repository = UploadRepository(request.app.state.pool)
    try:
        receipt = load_upload(repository, upload_id)
    except (Error, PoolTimeout):
        logger.exception("Could not load pipeline upload %s", upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Upload not found") from None
    except (OSError, ValueError):
        logger.exception("Could not load pipeline upload %s", upload_id)
        raise HTTPException(status_code=500, detail="Could not load upload") from None
    try:
        result = run_upload_step(
            root, receipt, step, repository, request.app.state.settings,
        )
        # Text and vectors are served elsewhere, not with every step result.
        return replace(result, pages=None, chunks=None).as_dict()
    except (Error, PoolTimeout):
        logger.exception("Could not persist pipeline step %s for %s", step, upload_id)
        raise HTTPException(status_code=503, detail="Upload database is unavailable") from None
    except UploadRejected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (OSError, ValueError):
        logger.exception("Pipeline step %s failed for upload %s", step, upload_id)
        raise HTTPException(status_code=409, detail="Stored upload is unavailable or invalid") from None
