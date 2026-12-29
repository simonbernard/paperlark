"""Documents, step 4: text per page from text layers or decoding, and from a vision model otherwise."""

from __future__ import annotations

from collections import Counter

from psycopg import Connection

from paperlark.pipeline import analysis, formats, profile, vision
from paperlark.pipeline.archive import Original, load_original
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import Page, StepFailed, StepRun


class ContentSummary(Summary):
    page_count: int
    sources: dict[str, int]
    # Pages the vision model read only up to its length limit.
    cut_off: int | None = None


CUT_OFF_NOTE = "[Reading stopped at the length limit; the page continues.]"


def sources(pages: tuple[Page, ...]) -> dict[str, int]:
    return dict(Counter(page.source for page in pages))


class ExtractContent(Step[tuple[Original, str], tuple[Page, ...]]):
    name = "extract_content"
    failure = ("content_extraction_failed", "Could not extract content")
    detailed_errors = True
    summary = ContentSummary

    def load(self, context: StepContext) -> tuple[Original, str]:
        """The original, and the tenant's language for descriptions of image pages."""
        original = load_original(context.store, context.data_dir, context.upload.id)
        return original, profile.language(context.store.pool)

    def run(self, context: StepContext, input: tuple[Original, str]) -> tuple[Page, ...]:
        input, language = input
        format = formats.get(input.content.format)
        if format is None or format.content is None:
            raise StepFailed(
                "content_format_not_supported",
                "Content extraction for this format is not implemented yet.",
            )
        try:
            extracted = format.content(input.data)
        except formats.PARSE_ERRORS as exc:
            if isinstance(exc, ValueError):
                raise
            raise ValueError("Could not read the document content") from None
        pages = list(extracted.pages)
        model = context.settings.vision_model
        for number, jpeg in extracted.images:
            reading = vision.read_page(context.models, model, jpeg, language)
            description = reading.description.strip()
            if isinstance(reading, vision.CutOffReading):
                # Tells the facts model, and anyone reading the page, that text is missing.
                description = f"{description} {CUT_OFF_NOTE}".strip()
            pages.append(Page(number, reading.visible_text, "vision", description or None, model))
        return tuple(sorted(pages, key=lambda page: page.page))

    def save(
        self, connection: Connection[Row], context: StepContext, output: tuple[Page, ...],
    ) -> StepRun:
        analysis.save_pages(connection, context.upload.id, "documents", output)
        cut_off = sum(bool(page.description and CUT_OFF_NOTE in page.description) for page in output)
        return self.succeeded(
            page_count=len(output), sources=sources(output), cut_off=cut_off or None,
        )
