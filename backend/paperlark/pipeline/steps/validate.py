"""Step 1 of both pipelines: identify the format and reject what the library cannot process."""

from __future__ import annotations

from psycopg import Connection

from paperlark.pipeline import formats
from paperlark.pipeline.archive import read_upload
from paperlark.pipeline.formats.base import Identification
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import StepRun


class ValidationSummary(Summary):
    format: str | None = None
    mime_type: str | None = None


class IdentifyAndValidate(Step[bytes, Identification]):
    name = "identify_and_validate"
    failure = ("validation_failed", "Could not read the upload for validation.")
    summary = ValidationSummary

    def load(self, context: StepContext) -> bytes:
        return read_upload(
            context.store, context.incoming, context.settings.data_dir, context.upload,
        )

    def run(self, context: StepContext, input: bytes) -> Identification:
        return formats.identify(
            input, context.upload.original_filename, context.settings.pipeline_upload_max_bytes,
            context.upload.library,
        )

    def save(
        self, connection: Connection[Row], context: StepContext, output: Identification,
    ) -> StepRun:
        connection.execute(
            "UPDATE uploads SET format = %s, mime_type = %s, updated_at = now() WHERE id = %s",
            (output.format, output.mime_type, context.upload.id),
        )
        # A rejection is a result, not an error: it is stored and the upload quarantined.
        return StepRun(
            self.name, "succeeded" if output.accepted else "failed",
            ValidationSummary(format=output.format, mime_type=output.mime_type)
            .model_dump(exclude_none=True),
            output.error_code, output.message,
        )

    def after_commit(self, context: StepContext, run: StepRun) -> None:
        if run.status == "failed":
            context.incoming.quarantine(context.upload.id)
