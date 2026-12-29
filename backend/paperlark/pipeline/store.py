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

from paperlark.db.tenancy import TenantPool
from paperlark.pipeline.types import ContentRef, StepRun, Upload, UploadNotFound, UploadTarget

Row = dict[str, Any]


class PipelineStore:
    def __init__(self, pool: TenantPool) -> None:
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
        self, upload: Upload, on_create: Callable[[Connection[Row]], None] | None = None,
    ) -> None:
        """Register the receipt; `on_create` runs in the same transaction, e.g. to enqueue work.

        An update runs the pipeline of its document's library.
        """
        target = upload.target
        with self.transaction() as connection:
            if on_create is not None:
                on_create(connection)
            connection.execute(
                """
                INSERT INTO uploads (
                    id, original_filename, declared_mime_type, size_bytes,
                    target_document_id, expected_revision, library, folder_path, inbox,
                    client_modified_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    coalesce(%s, (SELECT library FROM documents WHERE id = %s)), %s, %s, %s
                )
                """,
                (
                    upload.id, upload.original_filename, upload.declared_mime_type,
                    upload.size_bytes, target.document_id, target.expected_revision,
                    target.library, target.document_id, target.folder_path, target.inbox,
                    upload.client_modified_at,
                ),
            )

    def get(self, upload_id: UUID) -> Row:
        with self.connection() as connection:
            row = connection.execute(
                """
                SELECT id, origin, original_filename, declared_mime_type, size_bytes,
                       target_document_id, expected_revision, library, folder_path, inbox,
                       client_modified_at, format, mime_type, content_id, document_id,
                       state, created_at
                FROM uploads WHERE id = %s
                """,
                (upload_id,),
            ).fetchone()
        if row is None:
            raise UploadNotFound("Upload not found")
        return row

    def unfinished(self) -> list[UUID]:
        """Received files still in processing, and failed ones the user has not dismissed.

        A forgotten failure disappears after 30 days.
        """
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT id FROM uploads
                WHERE origin = 'upload' AND (
                    state IN ('received', 'processing')
                    OR (
                        state = 'failed' AND dismissed_at IS NULL
                        AND updated_at > now() - interval '30 days'
                    )
                )
                ORDER BY created_at, id
                """
            ).fetchall()
        return [row["id"] for row in rows]

    def dismiss(self, upload_id: UUID) -> bool:
        """Hide a failed upload from `unfinished`; False if it has not failed."""
        with self.transaction() as connection:
            row = connection.execute(
                """
                UPDATE uploads SET dismissed_at = coalesce(dismissed_at, now())
                WHERE id = %s AND state = 'failed'
                RETURNING id
                """,
                (upload_id,),
            ).fetchone()
        if row is not None:
            return True
        self.get(upload_id)
        return False

    def upload(self, row: Row, source: Path) -> Upload:
        """The receipt of an upload row from `get`."""
        return Upload(
            id=row["id"], source=source, original_filename=row["original_filename"],
            size_bytes=row["size_bytes"], declared_mime_type=row["declared_mime_type"],
            target=UploadTarget(
                library=row["library"], folder_path=row["folder_path"], inbox=row["inbox"],
                document_id=row["target_document_id"],
                expected_revision=row["expected_revision"],
            ),
            client_modified_at=row["client_modified_at"], created_at=row["created_at"],
            origin=row["origin"],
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

    def refresh_state(self, connection: Connection[Row], upload_id: UUID, filing: str) -> None:
        """Derive the run's overall state from its step runs.

        A filed run stays filed even if a later, optional step fails (a
        rejection never files); otherwise any failed step marks it as failed.
        """
        connection.execute(
            """
            UPDATE uploads AS u SET state = CASE
                WHEN p.status IN ('succeeded', 'skipped') THEN 'filed'
                WHEN EXISTS (
                    SELECT 1 FROM step_runs WHERE upload_id = u.id AND status = 'failed'
                ) THEN 'failed'
                WHEN EXISTS (SELECT 1 FROM step_runs WHERE upload_id = u.id) THEN 'processing'
                ELSE 'received'
            END, updated_at = now()
            FROM (SELECT %(upload)s::uuid AS id) AS target
            LEFT JOIN step_runs AS p ON p.upload_id = target.id AND p.step = %(filing)s
            WHERE u.id = target.id
            """,
            {"upload": upload_id, "filing": filing},
        )


def content_ref(connection: Connection[Row], upload_id: UUID) -> ContentRef | None:
    row = connection.execute(
        """
        SELECT c.id, c.sha256, c.archive_path, c.size_bytes, c.format, c.mime_type,
               c.technical, c.preview_path, c.captured_at
        FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
        WHERE u.id = %s
        """,
        (upload_id,),
    ).fetchone()
    return ContentRef(**row) if row is not None else None


def content_by_id(connection: Connection[Row], content_id: UUID) -> ContentRef:
    row = connection.execute(
        """
        SELECT id, sha256, archive_path, size_bytes, format, mime_type, technical,
               preview_path, captured_at
        FROM contents WHERE id = %s
        """,
        (content_id,),
    ).fetchone()
    if row is None:
        raise LookupError("Content not found")
    return ContentRef(**row)


def require_content(connection: Connection[Row], upload_id: UUID) -> ContentRef:
    content = content_ref(connection, upload_id)
    if content is None:
        raise ValueError("This step requires a stored original")
    return content

