from __future__ import annotations

import os
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID

if TYPE_CHECKING:
    from paperlark.core.config import Settings
    from paperlark.pipeline.facts import FactsInput
    from paperlark.pipeline.placement import PlacementInput


@dataclass(frozen=True)
class CompletedUpload:
    """Server-owned receipt issued only after durable upload completion."""

    upload_id: UUID
    source: Path
    original_filename: str
    size_bytes: int
    declared_mime_type: str | None = None
    file_id: UUID | None = None
    expected_revision: int | None = None


@dataclass(frozen=True)
class PipelineContext:
    source: Path
    upload: CompletedUpload | None = None
    simulation: bool = False
    data_dir: Path | None = None
    validation: StepResult | None = None
    original: StepResult | None = None
    settings: Settings | None = None
    facts_input: FactsInput | None = None
    placement_input: PlacementInput | None = None
    embedding_input: tuple[dict[str, object], ...] | None = None


@dataclass(frozen=True)
class StepResult:
    step: str
    status: Literal["not_implemented", "pending", "succeeded", "failed"] = "not_implemented"
    format: str | None = None
    mime_type: str | None = None
    error_code: str | None = None
    message: str | None = None
    sha256: str | None = None
    archive_path: str | None = None
    size_bytes: int | None = None
    reused: bool | None = None
    technical_data: dict[str, object] | None = None
    preview_path: str | None = None
    page_count: int | None = None
    sources: dict[str, int] | None = None
    pages: list[dict[str, object]] | None = None
    kind: Literal["document", "photo"] | None = None
    facts: dict[str, object] | None = None
    model: str | None = None
    prompt_version: int | None = None
    location: dict[str, object] | None = None
    chunk_count: int | None = None
    chunks: list[dict[str, object]] | None = None

    def as_dict(self) -> dict[str, object]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class PipelineSimulation:
    source: Path
    steps: tuple[StepResult, ...]


def receive_source(context: PipelineContext) -> StepResult:
    """Accept an API-completed upload; do not watch files or perform the update."""
    if context.simulation:
        return StepResult("receive_source")

    upload = context.upload
    if upload is None:
        raise ValueError("A completed upload receipt is required")
    if context.source != upload.source:
        raise ValueError("Source does not match the completed upload")
    if not upload.original_filename.strip() or upload.size_bytes < 0:
        raise ValueError("Invalid completed upload metadata")
    if (upload.file_id is None) != (upload.expected_revision is None):
        raise ValueError("Updates require both a file ID and an expected revision")
    if upload.expected_revision is not None and upload.expected_revision < 1:
        raise ValueError("Expected revision must be positive")

    fd = os.open(context.source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Completed upload is not a regular file")
        if info.st_size != upload.size_bytes:
            raise ValueError("Completed upload size does not match its receipt")
    finally:
        os.close(fd)

    return StepResult("receive_source", "succeeded")


def identify_and_validate(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("identify_and_validate")
    if context.upload is None:
        raise ValueError("A completed upload receipt is required")
    receive_source(context)
    from paperlark.pipeline.validation import validate_file

    return validate_file(context.source, context.upload.original_filename)


def hash_and_store_original(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("hash_and_store_original")
    receive_source(context)
    from paperlark.pipeline.original import archive_original

    return archive_original(context)


def extract_technical_data(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("extract_technical_data")
    from paperlark.pipeline.technical import extract_technical

    return extract_technical(context)


def extract_content(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("extract_content")
    from paperlark.pipeline.content import extract_pages

    return extract_pages(context)


def extract_facts(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("extract_facts")
    from paperlark.pipeline.facts import extract

    return extract(context)


def place_document(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("place_document")
    from paperlark.pipeline.placement import place

    return place(context)


def create_embeddings(context: PipelineContext) -> StepResult:
    if context.simulation:
        return StepResult("create_embeddings")
    from paperlark.pipeline.embeddings import create

    return create(context)


def pipeline_steps() -> tuple[Callable[[PipelineContext], StepResult], ...]:
    return (
        receive_source,
        identify_and_validate,
        hash_and_store_original,
        extract_technical_data,
        extract_content,
        extract_facts,
        place_document,
        create_embeddings,
    )


def simulate_pipeline(source: Path) -> PipelineSimulation:
    """Simulate the planned stages without reading or processing the file."""
    context = PipelineContext(source=source, simulation=True)
    return PipelineSimulation(
        source=source, steps=tuple(step(context) for step in pipeline_steps())
    )
