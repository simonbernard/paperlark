"""Step 3 of both pipelines: read technical metadata and store a bounded preview next to the original.

Both depend on the bytes alone and are stored with the content.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from paperlark.pipeline import formats
from paperlark.pipeline.archive import Original, load_original, write_preview
from paperlark.pipeline.formats.base import Technical
from paperlark.pipeline.step import Step, StepContext
from paperlark.pipeline.store import Row, content_ref, require_content
from paperlark.pipeline.types import StepFailed, StepRun


@dataclass(frozen=True)
class Extracted:
    technical: Technical
    preview_path: str


class ExtractTechnicalData(Step[Original, Extracted]):
    name = "extract_technical_data"
    failure = (
        "technical_extraction_failed",
        "Could not read technical metadata or store the preview; original retained for retry.",
    )
    content_scoped = True

    def load(self, context: StepContext) -> Original:
        return load_original(context.store, context.settings.data_dir, context.upload.id)

    def run(self, context: StepContext, input: Original) -> Extracted:
        format = formats.get(input.content.format)
        if format is None or format.technical is None:
            raise StepFailed(
                "technical_format_not_supported",
                "Technical extraction for this format is not implemented yet.",
            )
        try:
            technical = format.technical(input.data)
        except formats.PARSE_ERRORS:
            raise ValueError("Could not read technical metadata or generate the preview") from None
        path = write_preview(
            context.settings.data_dir, input.content, technical.preview_extension, technical.preview,
        )
        return Extracted(technical, path)

    def save(self, connection: Connection[Row], context: StepContext, output: Extracted) -> StepRun:
        content = require_content(connection, context.upload.id)
        connection.execute(
            """
            UPDATE contents SET technical = %s, preview_path = %s, captured_at = %s,
                updated_at = now()
            WHERE id = %s
            """,
            (
                Jsonb(output.technical.metadata), output.preview_path,
                output.technical.captured_at, content.id,
            ),
        )
        return self.succeeded()

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        content = content_ref(connection, upload_id)
        if content is None:
            return {}
        return {"technical_data": content.technical, "preview_path": content.preview_path}
