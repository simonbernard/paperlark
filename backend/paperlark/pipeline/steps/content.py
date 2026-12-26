"""Step 5: text per page from text layers or decoding, and from a vision model otherwise."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace

from psycopg import Connection

from paperlark.pipeline import formats, vision
from paperlark.pipeline.archive import Original, load_original
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, require_content
from paperlark.pipeline.types import Kind, Page, StepFailed, StepRun


@dataclass(frozen=True)
class Pages:
    pages: tuple[Page, ...]
    kind: Kind


class ContentSummary(Summary):
    page_count: int
    sources: dict[str, int]
    # Missing in runs from before photos were told apart.
    kind: Kind | None = None
    reused: bool


def sources(pages: tuple[Page, ...]) -> dict[str, int]:
    return dict(Counter(page.source for page in pages))


class ExtractContent(Step[Original, Pages]):
    name = "extract_content"
    requires = ("extract_technical_data",)
    failure = ("content_extraction_failed", "Could not extract content")
    detailed_errors = True
    content_scoped = True
    summary = ContentSummary

    def reuse(self, context: StepContext) -> StepRun | None:
        """Pages belong to the bytes; reuse them if the current vision model read them."""
        with context.store.connection() as connection:
            rows = connection.execute(
                """
                SELECT p.source, p.model, c.kind
                FROM uploads AS u
                JOIN contents AS c ON c.id = u.content_id
                JOIN content_pages AS p ON p.content_id = c.id
                WHERE u.id = %s AND c.kind IS NOT NULL
                """,
                (context.upload.id,),
            ).fetchall()
        if not rows or any(
            row["source"] == "vision" and row["model"] != context.settings.vision_model
            for row in rows
        ):
            return None
        counts = Counter(row["source"] for row in rows)
        return self.succeeded(
            page_count=len(rows), sources=dict(counts), kind=rows[0]["kind"], reused=True,
        )

    def load(self, context: StepContext) -> Original:
        return load_original(context.store, context.data_dir, context.upload.id)

    def run(self, context: StepContext, input: Original) -> Pages:
        format = formats.get(input.content.format)
        if format is None or format.content is None:
            raise StepFailed(
                "content_format_not_supported",
                "Content extraction for this format is not implemented yet.",
            )
        try:
            extracted = format.content(input.data)
        except ValueError:
            raise
        except formats.PARSE_ERRORS:
            raise ValueError("Could not read the document content") from None
        pages = list(extracted.pages)
        kind: Kind = "document"
        model = context.settings.vision_model
        for number, jpeg in extracted.images:
            result = vision.transcribe(context.models, model, jpeg)
            pages.append(Page(
                number, result.visible_text, "vision", result.description.strip() or None, model,
            ))
            if extracted.may_be_photo and result.kind == "photo":
                kind = "photo"
        # PostgreSQL text cannot store NUL characters.
        cleaned = tuple(
            replace(page, text=page.text.replace("\x00", ""))
            for page in sorted(pages, key=lambda page: page.page)
        )
        return Pages(cleaned, kind)

    def save(self, connection: Connection[Row], context: StepContext, output: Pages) -> StepRun:
        content = require_content(connection, context.upload.id)
        connection.execute("DELETE FROM content_pages WHERE content_id = %s", (content.id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO content_pages (content_id, page, text, description, source, model)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                [
                    (content.id, page.page, page.text, page.description, page.source, page.model)
                    for page in output.pages
                ],
            )
        connection.execute(
            "UPDATE contents SET kind = %s, updated_at = now() WHERE id = %s",
            (output.kind, content.id),
        )
        return self.succeeded(
            page_count=len(output.pages), sources=sources(output.pages), kind=output.kind,
            reused=False,
        )

