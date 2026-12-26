"""Persistence shared by all steps: uploads, the step_runs log, and content references.

Each step stores its own domain data in its `save`; this module knows no step.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from paperlark.pipeline.types import ContentRef, Page, StepRun, Upload, UploadNotFound

Row = dict[str, Any]


class PipelineStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self.pool = pool

    @contextmanager
    def connection(self) -> Iterator[Connection[Row]]:
        with self.pool.connection(timeout=5) as connection:
            yield connection

    @contextmanager
    def transaction(self) -> Iterator[Connection[Row]]:
        with self.pool.connection(timeout=5) as connection, connection.transaction():
            yield connection

    def create_upload(
        self, upload: Upload, received: StepRun,
        on_create: Callable[[Connection[Row]], None] | None = None,
    ) -> None:
        """Register the receipt; `on_create` runs in the same transaction, e.g. to enqueue work."""
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO uploads (
                    id, original_filename, declared_mime_type, size_bytes,
                    document_id, expected_revision, library, folder_path, inbox,
                    client_modified_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    upload.id, upload.original_filename, upload.declared_mime_type,
                    upload.size_bytes, upload.document_id, upload.expected_revision,
                    upload.library, upload.folder_path, upload.inbox, upload.client_modified_at,
                ),
            )
            self.save_run(connection, upload.id, received)
            if on_create is not None:
                on_create(connection)

    def get(self, upload_id: UUID) -> Row:
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT id, original_filename, declared_mime_type, size_bytes, document_id,
                       expected_revision, library, folder_path, inbox, client_modified_at,
                       state, content_id, created_at
                FROM uploads WHERE id = %s
                """,
                (upload_id,),
            ).fetchone()
        if row is None:
            raise UploadNotFound("Upload not found")
        return row

    def upload(self, upload_id: UUID, source: Path) -> Upload:
        row = self.get(upload_id)
        # document_id also records the document a new upload was filed as; the
        # receipt only names it as the target of an update.
        update = row["expected_revision"] is not None
        return Upload(
            id=row["id"], source=source, original_filename=row["original_filename"],
            size_bytes=row["size_bytes"], declared_mime_type=row["declared_mime_type"],
            document_id=row["document_id"] if update else None,
            expected_revision=row["expected_revision"],
            library=row["library"], folder_path=row["folder_path"], inbox=row["inbox"],
            client_modified_at=row["client_modified_at"], created_at=row["created_at"],
        )

    def runs(self, upload_id: UUID) -> dict[str, Row]:
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT step, status, result, error_code, message
                FROM step_runs WHERE upload_id = %s
                """,
                (upload_id,),
            ).fetchall()
        return {row["step"]: row for row in rows}

    def save_run(self, connection: Connection[Row], upload_id: UUID, run: StepRun) -> None:
        connection.execute(
            """
            INSERT INTO step_runs (upload_id, step, status, result, error_code, message, finished_at)
            VALUES (%s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (upload_id, step) DO UPDATE SET
                status = EXCLUDED.status, result = EXCLUDED.result,
                error_code = EXCLUDED.error_code, message = EXCLUDED.message,
                finished_at = EXCLUDED.finished_at, updated_at = now()
            """,
            (
                upload_id, run.step, run.status, Jsonb(dict(run.summary)) if run.summary else None,
                run.error_code, run.message,
            ),
        )

    def refresh_state(
        self, connection: Connection[Row], upload_id: UUID, validation: str, filing: str,
    ) -> None:
        """Derive the upload's overall state from its step runs.

        Rejected uploads are failed; placed uploads are filed even if an optional
        later step fails; otherwise any failed step marks the upload as failed.
        """
        connection.execute(
            """
            UPDATE uploads AS u SET state = CASE
                WHEN v.status = 'failed' THEN 'failed'
                WHEN p.status IN ('succeeded', 'skipped') THEN 'filed'
                WHEN EXISTS (
                    SELECT 1 FROM step_runs WHERE upload_id = u.id AND status = 'failed'
                ) THEN 'failed'
                WHEN v.status = 'succeeded' THEN 'processing'
                ELSE 'received'
            END, updated_at = now()
            FROM (SELECT %(upload)s::uuid AS id) AS target
            LEFT JOIN step_runs AS v ON v.upload_id = target.id AND v.step = %(validation)s
            LEFT JOIN step_runs AS p ON p.upload_id = target.id AND p.step = %(filing)s
            WHERE u.id = target.id
            """,
            {"upload": upload_id, "validation": validation, "filing": filing},
        )


def content_ref(connection: Connection[Row], upload_id: UUID) -> ContentRef | None:
    row = connection.execute(
        """
        SELECT c.id, c.sha256, c.archive_path, c.size_bytes, c.format, c.mime_type, c.kind,
               c.technical, c.preview_path, c.captured_at
        FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
        WHERE u.id = %s
        """,
        (upload_id,),
    ).fetchone()
    return ContentRef(**row) if row is not None else None


def require_content(connection: Connection[Row], upload_id: UUID) -> ContentRef:
    content = content_ref(connection, upload_id)
    if content is None:
        raise ValueError("This step requires a stored original")
    return content


def load_pages(connection: Connection[Row], upload_id: UUID) -> tuple[Page, ...]:
    rows = connection.execute(
        """
        SELECT p.page, p.text, p.description, p.source, p.model
        FROM uploads AS u JOIN content_pages AS p ON p.content_id = u.content_id
        WHERE u.id = %s ORDER BY p.page
        """,
        (upload_id,),
    ).fetchall()
    return tuple(Page(**row) for row in rows)
