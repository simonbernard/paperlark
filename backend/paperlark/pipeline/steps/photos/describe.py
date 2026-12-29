"""Photos, step 4: what the photo shows and the text visible in it, by a vision model."""

from __future__ import annotations

from psycopg import Connection

from paperlark.pipeline import analysis, formats, profile, vision
from paperlark.pipeline.archive import Original, load_original
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import Page, StepFailed, StepRun


class DescriptionSummary(Summary):
    model: str


class DescribePhoto(Step[tuple[Original, str], Page]):
    name = "describe_photo"
    failure = ("photo_description_failed", "Could not describe the photo")
    detailed_errors = True
    summary = DescriptionSummary

    def load(self, context: StepContext) -> tuple[Original, str]:
        """The photo, and the tenant's language for its description."""
        original = load_original(context.store, context.data_dir, context.upload.id)
        return original, profile.language(context.store.pool)

    def run(self, context: StepContext, input: tuple[Original, str]) -> Page:
        input, language = input
        format = formats.get(input.content.format)
        if format is None or format.content is None or not formats.is_image(format.name):
            raise StepFailed("not_an_image", "The media library takes images only.")
        try:
            extracted = format.content(input.data)
        except formats.PARSE_ERRORS as exc:
            if isinstance(exc, ValueError):
                raise
            raise ValueError("Could not read the image") from None
        _number, jpeg = extracted.images[0]
        model = context.settings.vision_model
        described = vision.describe_photo(context.models, model, jpeg, language)
        return Page(1, described.visible_text, "vision", described.description.strip(), model)

    def save(self, connection: Connection[Row], context: StepContext, output: Page) -> StepRun:
        analysis.save_pages(connection, context.upload.id, "photos", (output,))
        return self.succeeded(model=context.settings.vision_model)
