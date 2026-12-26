"""Step 3: hash the bytes and store them unchanged in the shared hash archive."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.storage import StoredOriginal
from paperlark.pipeline import formats
from paperlark.pipeline.archive import archive_upload
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, content_ref
from paperlark.pipeline.types import StepRun


@dataclass(frozen=True)
class Validated:
    format: str
    mime_type: str
    extension: str


@dataclass(frozen=True)
class Archived:
    validated: Validated
    stored: StoredOriginal


class ArchiveSummary(Summary):
    reused: bool


class HashAndStoreOriginal(Step[Validated, Archived]):
    name = "hash_and_store_original"
    requires = ("identify_and_validate",)
    failure = (
        "original_storage_failed",
        "Could not safely store the original; upload retained for retry.",
    )
    summary = ArchiveSummary

    def load(self, context: StepContext) -> Validated:
        with context.store.connection() as connection:
            row = connection.execute(
                """
                SELECT result ->> 'format' AS format, result ->> 'mime_type' AS mime_type
                FROM step_runs
                WHERE upload_id = %s AND step = 'identify_and_validate' AND status = 'succeeded'
                """,
                (context.upload.id,),
            ).fetchone()
        format = formats.get(row["format"] if row else None)
        if row is None or format is None or row["mime_type"] is None:
            raise ValueError("Validated format has no archive extension")
        return Validated(format.name, row["mime_type"], format.archive_extension)

    def run(self, context: StepContext, input: Validated) -> Archived:
        return Archived(input, archive_upload(context.data_dir, context.upload, input.extension))

    def save(self, connection: Connection[Row], context: StepContext, output: Archived) -> StepRun:
        validated, stored = output.validated, output.stored
        content = connection.execute(
            """
            INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (sha256) DO UPDATE SET updated_at = now()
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

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        content = content_ref(connection, upload_id)
        if content is None:
            return {}
        return {
            "sha256": content.sha256, "archive_path": content.archive_path,
            "size_bytes": content.size_bytes,
        }
