"""Step 1: accept an API-completed upload; no file watching, no update yet."""

from __future__ import annotations

import os
import stat

from psycopg import Connection

from paperlark.pipeline.step import Step, StepContext
from paperlark.library.folders import valid_path
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import StepRun, Upload


def check_source(upload: Upload) -> None:
    """The receipt is consistent and its file is still the completed upload."""
    if not upload.original_filename.strip() or upload.size_bytes < 0:
        raise ValueError("Invalid completed upload metadata")
    if (upload.document_id is None) != (upload.expected_revision is None):
        raise ValueError("Updates require both a document ID and an expected revision")
    if upload.expected_revision is not None and upload.expected_revision < 1:
        raise ValueError("Expected revision must be positive")
    if upload.expected_revision is not None and (
        upload.library is not None or upload.folder_path is not None or upload.inbox
    ):
        raise ValueError("Updates keep their library and folder")
    if upload.folder_path is not None and (
        upload.library != "documents" or upload.inbox or not valid_path(upload.folder_path)
    ):
        raise ValueError("Invalid target folder")
    fd = os.open(upload.source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Completed upload is not a regular file")
        if info.st_size != upload.size_bytes:
            raise ValueError("Completed upload size does not match its receipt")
    finally:
        os.close(fd)


class ReceiveSource(Step[Upload, Upload]):
    name = "receive_source"
    failure = ("source_unavailable", "The completed upload is missing or changed.")

    def load(self, context: StepContext) -> Upload:
        return context.upload

    def run(self, context: StepContext, input: Upload) -> Upload:
        check_source(input)
        return input

    def save(self, connection: Connection[Row], context: StepContext, output: Upload) -> StepRun:
        return self.succeeded()
