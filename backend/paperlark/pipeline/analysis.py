"""What one pipeline run read from a content: its analysis.

Every run analyzes anew with its library's pipeline, so documents never share
an analysis. An analysis has the run's ID; register steps attach it to the
document (`library.documents.attach_analysis`).
"""

from __future__ import annotations

from uuid import UUID

from psycopg import Connection

from paperlark.pipeline.store import Row
from paperlark.pipeline.types import Library, Page


def ensure(connection: Connection[Row], run_id: UUID, library: Library) -> None:
    connection.execute(
        "INSERT INTO analyses (id, library) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
        (run_id, library),
    )


def save_pages(
    connection: Connection[Row], run_id: UUID, library: Library, pages: tuple[Page, ...],
) -> None:
    """Replace the run's pages; PostgreSQL text cannot store NUL characters."""
    ensure(connection, run_id, library)
    connection.execute("DELETE FROM analysis_pages WHERE analysis_id = %s", (run_id,))
    with connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO analysis_pages (analysis_id, page, text, description, source, model)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            [
                (run_id, page.page, page.text.replace("\x00", ""), page.description,
                 page.source, page.model)
                for page in pages
            ],
        )


def load_pages(connection: Connection[Row], run_id: UUID) -> tuple[Page, ...]:
    rows = connection.execute(
        """
        SELECT page, text, description, source, model FROM analysis_pages
        WHERE analysis_id = %s ORDER BY page
        """,
        (run_id,),
    ).fetchall()
    return tuple(Page(**row) for row in rows)
