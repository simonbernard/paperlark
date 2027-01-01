"""Moving a document to the other library, which only the user does.

The document moves at once, keeping its name; then a run of the new library's
pipeline analyzes it anew from the archived bytes, as if it had been uploaded
there.
"""

from __future__ import annotations

from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.errors import InvalidInput
from paperlark.jobs import queue
from paperlark.jobs.kinds import PROCESS_UPLOAD, UPLOAD_PRIORITY
from paperlark.library import documents
from paperlark.pipeline import formats
from paperlark.pipeline.store import Row, content_by_id
from paperlark.pipeline.types import Library


def move(
    connection: Connection[Row], document_id: UUID, library: Library,
    folder_id: UUID | None = None, max_attempts: int = queue.DEFAULT_MAX_ATTEMPTS,
    into_date_folder: bool = True,
) -> UUID:
    """Move the document into `folder_id` of `library`, or its root; a photo, with
    `into_date_folder`, into its date folder. Returns the run."""
    document = documents.get(connection, document_id)
    content = content_by_id(connection, document.content_id)
    if library == "photos" and not formats.is_image(content.format):
        raise InvalidInput("The media library takes images only", "not_an_image")
    documents.change_library(connection, document_id, library, folder_id, into_date_folder)
    run_id = uuid4()
    connection.execute(
        """
        INSERT INTO uploads (
            id, origin, original_filename, size_bytes, library, format, mime_type,
            content_id, document_id
        )
        VALUES (%s, 'move', %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            run_id, document.filename, content.size_bytes, library, content.format,
            content.mime_type, content.id, document_id,
        ),
    )
    queue.enqueue(
        connection, PROCESS_UPLOAD, {"upload_id": str(run_id)}, run_id, max_attempts,
        UPLOAD_PRIORITY,
    )
    return run_id
