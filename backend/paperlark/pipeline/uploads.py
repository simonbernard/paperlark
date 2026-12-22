from __future__ import annotations

import fcntl
import logging
import os
from collections.abc import AsyncIterable
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from psycopg import Error
from psycopg_pool import PoolTimeout
from starlette.concurrency import run_in_threadpool

from paperlark.core.config import Settings
from paperlark.core.storage import sync_directory
from paperlark.pipeline.ingest import (
    CompletedUpload,
    PipelineContext,
    StepResult,
    create_embeddings,
    extract_content,
    extract_facts,
    extract_technical_data,
    hash_and_store_original,
    identify_and_validate,
    pipeline_steps,
    place_document,
    receive_source,
)
from paperlark.pipeline.repository import UploadRepository

RESULT_ADAPTER = TypeAdapter(StepResult)
IMPLEMENTED = {
    identify_and_validate, hash_and_store_original, extract_technical_data, extract_content,
    extract_facts, place_document, create_embeddings,
}
FAILURES = {
    "hash_and_store_original": (
        "original_storage_failed",
        "Could not safely store the original; upload retained for retry.",
    ),
    "extract_technical_data": (
        "technical_extraction_failed",
        "Could not read technical metadata or store the preview; original retained for retry.",
    ),
    "extract_content": ("content_extraction_failed", "Could not extract content"),
    "extract_facts": ("facts_extraction_failed", "Could not extract facts"),
    "place_document": ("placement_failed", "Could not place the document"),
    "create_embeddings": ("embedding_failed", "Could not create embeddings"),
}
# Their exception messages explain model or input problems and contain no document text.
DETAILED_FAILURES = {"extract_content", "extract_facts", "create_embeddings"}
logger = logging.getLogger(__name__)


class UploadTooLarge(ValueError):
    pass


class IncompleteUpload(ValueError):
    pass


class UploadRejected(ValueError):
    pass


def upload_directory(root: Path, upload_id: UUID) -> Path:
    directory = root / str(upload_id)
    failed = root.parent / "failed" / "uploads" / str(upload_id)
    if directory.exists() and failed.exists():
        raise ValueError("Upload exists in both received and failed storage")
    return failed if failed.exists() else directory


class UploadReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    upload_id: UUID
    original_filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=0)
    declared_mime_type: str | None = Field(default=None, max_length=255)

    def context(self, root: Path) -> PipelineContext:
        source = upload_directory(root, self.upload_id) / "source"
        upload = CompletedUpload(
            upload_id=self.upload_id,
            source=source,
            original_filename=self.original_filename,
            size_bytes=self.size_bytes,
            declared_mime_type=self.declared_mime_type,
        )
        return PipelineContext(source=source, upload=upload, data_dir=root.parent)


async def store_upload(
    root: Path,
    repository: UploadRepository,
    filename: str,
    mime_type: str | None,
    chunks: AsyncIterable[bytes],
    max_bytes: int,
    expected_size: int | None = None,
) -> UploadReceipt:
    upload_id = uuid4()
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

        receipt = UploadReceipt(
            upload_id=upload_id,
            original_filename=filename,
            size_bytes=size,
            declared_mime_type=mime_type,
        )
        (directory / "source.part").rename(directory / "source")
        sync_directory(directory)
        sync_directory(root)
        published = True
        received = receive_source(receipt.context(root))
        try:
            await run_in_threadpool(
                repository.create,
                upload_id,
                receipt.model_dump(mode="json", exclude={"upload_id"}),
                received,
            )
        except (Error, PoolTimeout):
            logger.exception("Could not register completed upload %s; original retained", upload_id)
            raise
        return receipt
    finally:
        if not published:
            for name in ("source.part", "source"):
                (directory / name).unlink(missing_ok=True)
            directory.rmdir()


def load_upload(repository: UploadRepository, upload_id: UUID) -> UploadReceipt:
    row = repository.get(upload_id)
    return UploadReceipt.model_validate({
        "upload_id": upload_id,
        "original_filename": row["original_filename"],
        "size_bytes": row["size_bytes"],
        "declared_mime_type": row["declared_mime_type"],
    })


def load_steps(repository: UploadRepository, upload_id: UUID) -> dict[str, StepResult]:
    results = {}
    for name, content in repository.steps(upload_id).items():
        result = RESULT_ADAPTER.validate_python(content)
        if result.step != name or result.status not in {"succeeded", "failed"}:
            raise ValueError("Invalid stored step result")
        results[name] = result
    return results


def load_step(
    repository: UploadRepository, upload_id: UUID, name: str
) -> StepResult | None:
    return load_steps(repository, upload_id).get(name)


def quarantine_upload(root: Path, receipt: UploadReceipt) -> None:
    source = upload_directory(root, receipt.upload_id)
    failed_root = root.parent / "failed" / "uploads"
    if source.parent == failed_root:
        return
    failed_root.mkdir(parents=True, exist_ok=True)
    sync_directory(failed_root.parent.parent)
    sync_directory(failed_root.parent)
    target = failed_root / str(receipt.upload_id)
    if target.exists():
        raise FileExistsError("Failed upload destination already exists")
    source.rename(target)
    sync_directory(failed_root)
    sync_directory(root)


def describe_upload(
    root: Path, receipt: UploadReceipt, repository: UploadRepository
) -> dict[str, object]:
    received = receive_source(receipt.context(root))
    directory = upload_directory(root, receipt.upload_id)
    stored = load_steps(repository, receipt.upload_id)
    stored["receive_source"] = received
    return {
        **receipt.model_dump(mode="json"),
        "state": repository.get(receipt.upload_id)["state"],
        "storage_path": str(directory.relative_to(root.parent)),
        "steps": [
            stored.get(
                step.__name__,
                StepResult(step.__name__, "pending" if step in IMPLEMENTED else "not_implemented"),
            ).as_dict()
            for step in pipeline_steps()
        ],
    }


def run_upload_step(
    root: Path, receipt: UploadReceipt, name: str, repository: UploadRepository,
    settings: Settings | None = None,
) -> StepResult:
    step = next((step for step in pipeline_steps() if step.__name__ == name), None)
    if step is None:
        raise KeyError(name)
    directory = upload_directory(root, receipt.upload_id)
    with (directory / ".lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        context = replace(receipt.context(root), settings=settings)
        receive_source(context)
        stored = load_steps(repository, receipt.upload_id)
        validation = stored.get("identify_and_validate")
        if step is identify_and_validate:
            if validation is None:
                validation = step(context)
                repository.save_step(receipt.upload_id, validation)
            if validation.status == "failed":
                quarantine_upload(root, receipt)
            return validation
        if validation is not None and validation.status == "failed" and step is not receive_source:
            raise UploadRejected("Upload failed validation; later steps cannot run")
        if validation is None and step is not receive_source:
            raise UploadRejected("Run identify_and_validate before later steps")
        context = replace(context, validation=validation)
        if step not in {receive_source, hash_and_store_original}:
            original = stored.get("hash_and_store_original")
            if original is None or original.status != "succeeded":
                raise UploadRejected("Run hash_and_store_original before later steps")
            context = replace(context, original=original)
        if step not in {receive_source, hash_and_store_original, extract_technical_data}:
            technical = stored.get("extract_technical_data")
            if technical is None or technical.status != "succeeded":
                raise UploadRejected("Run extract_technical_data before later steps")
        if step not in {
            receive_source, hash_and_store_original, extract_technical_data, extract_content,
        }:
            content = stored.get("extract_content")
            if content is None or content.status != "succeeded":
                raise UploadRejected("Run extract_content before later steps")
        # Embeddings need only the text; placement needs the facts.
        if step is place_document:
            facts = stored.get("extract_facts")
            if facts is None or facts.status != "succeeded":
                raise UploadRejected("Run extract_facts before later steps")
        if step is extract_content:
            # Text belongs to the bytes: reuse pages extracted for an identical upload.
            existing = repository.content_summary(receipt.upload_id)
            if existing is not None:
                sources, kind = existing
                result = StepResult(
                    name, "succeeded", page_count=sum(sources.values()), sources=sources,
                    reused=True, kind="photo" if kind == "photo" else "document",
                )
                repository.save_step(receipt.upload_id, result, validation)
                return result
        if step is extract_facts:
            # Facts belong to the bytes: reuse them for an identical upload.
            existing_facts = repository.facts(receipt.upload_id)
            if existing_facts is not None:
                result = StepResult(
                    name, "succeeded", reused=True, kind=existing_facts.pop("kind"),
                    facts=existing_facts,
                )
                repository.save_step(receipt.upload_id, result, validation)
                return result
            context = replace(context, facts_input=repository.facts_input(receipt.upload_id))
        if step is place_document:
            context = replace(
                context, placement_input=repository.placement_input(receipt.upload_id),
            )
        if step is create_embeddings:
            model = settings.embedding_model if settings else None
            count = repository.chunk_count(receipt.upload_id, model) if model else None
            if count is not None:
                result = StepResult(name, "succeeded", chunk_count=count, reused=True, model=model)
                return repository.save_step(receipt.upload_id, result, validation)
            context = replace(
                context, embedding_input=tuple(repository.content_pages(receipt.upload_id)),
            )
        try:
            result = step(context)
        except (OSError, ValueError) as exc:
            if name in FAILURES:
                code, message = FAILURES[name]
                if name in DETAILED_FAILURES:
                    message = f"{message}: {exc}"[:500]
                repository.save_step(
                    receipt.upload_id, StepResult(name, "failed", error_code=code, message=message),
                )
            raise
        if step in {extract_content, extract_facts, create_embeddings}:
            result = replace(result, reused=False)
        if result.status != "not_implemented":
            result = repository.save_step(receipt.upload_id, result, validation)
        return result
