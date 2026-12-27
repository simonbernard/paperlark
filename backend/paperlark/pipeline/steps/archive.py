"""Step 2 of both pipelines: hash the bytes and store them unchanged in the tenant's hash archive.

Once the archived original is stored and committed, the incoming file is removed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.storage import StoredOriginal
from paperlark.pipeline import formats
from paperlark.pipeline.archive import archive_upload
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, content_ref
from paperlark.pipeline.types import ContentRef, StepRun


@dataclass(frozen=True)
class Validated:
    format: str
    mime_type: str
    extension: str
    # Set when an earlier run archived the bytes and removed the incoming file.
    archived: ContentRef | None = None


@dataclass(frozen=True)
class Archived:
    validated: Validated
    stored: StoredOriginal


class ArchiveSummary(Summary):
    reused: bool


class HashAndStoreOriginal(Step[Validated, Archived]):
    name = "hash_and_store_original"
    failure = (
        "original_storage_failed",
        "Could not safely store the original; upload retained for retry.",
    )
    summary = ArchiveSummary

    def load(self, context: StepContext) -> Validated:
        with context.store.connection() as connection:
            row = connection.execute(
                "SELECT format, mime_type FROM uploads WHERE id = %s", (context.upload.id,),
            ).fetchone()
            archived = None if context.upload.source.exists() else content_ref(
                connection, context.upload.id,
            )
        format = formats.get(row["format"] if row else None)
        if row is None or format is None or row["mime_type"] is None:
            raise ValueError("Validated format has no archive extension")
        if archived is None and not context.upload.source.exists():
            raise FileNotFoundError("The upload's file is missing")
        return Validated(format.name, row["mime_type"], format.archive_extension, archived)

    def run(self, context: StepContext, input: Validated) -> Archived:
        if input.archived is not None:
            content = input.archived
            stored = StoredOriginal(content.sha256, Path(content.archive_path), content.size_bytes, True)
            return Archived(input, stored)
        stored = archive_upload(context.data_dir, context.upload, input.extension)
        return Archived(input, stored)

    def save(self, connection: Connection[Row], context: StepContext, output: Archived) -> StepRun:
        validated, stored = output.validated, output.stored
        content = connection.execute(
            """
            INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, sha256) DO UPDATE SET updated_at = now()
            RETURNING id
            """,
            (
                uuid4(), stored.sha256, stored.size_bytes, validated.format,
                validated.mime_type, str(stored.archive_path),
            ),
        ).fetchone()
        assert content is not None
        connection.execute(
            "UPDATE uploads SET content_id = %s, updated_at = now() WHERE id = %s",
            (content["id"], context.upload.id),
        )
        return self.succeeded(reused=stored.reused)

    def after_commit(self, context: StepContext, run: StepRun) -> None:
        # The archive write was synced to disk and the run is committed: the copy is redundant.
        if run.status == "succeeded":
            context.incoming.remove(context.upload.id)

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        content = content_ref(connection, upload_id)
        if content is None:
            return {}
        return {
            "sha256": content.sha256, "archive_path": content.archive_path,
            "size_bytes": content.size_bytes,
        }
