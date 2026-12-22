from __future__ import annotations

from collections import Counter

import pypdfium2 as pdfium
from PIL import Image

from paperlark.pipeline.formats import image, pdf, text
from paperlark.pipeline.formats.image import PHOTO_EXTENSIONS
from paperlark.pipeline.ingest import PipelineContext, StepResult
from paperlark.pipeline.original import read_archived_original

STEP = "extract_content"


def summary(pages: list[dict[str, object]]) -> dict[str, int]:
    return dict(Counter(str(page["source"]) for page in pages))


def extract_pages(context: PipelineContext) -> StepResult:
    content = read_archived_original(context)
    validation = context.validation
    assert validation is not None
    try:
        if validation.format in {format.lower() for format in PHOTO_EXTENSIONS}:
            if context.settings is None:
                raise ValueError("Image content extraction requires a vision model")
            pages = image.extract_content(content, context.settings)
        elif validation.format == "pdf":
            pages = pdf.extract_content(content, context.settings)
        elif validation.format in {"text", "html"}:
            pages = text.extract_content(content, validation.format)
        else:
            return StepResult(
                STEP, "failed", error_code="content_format_not_supported",
                message="Content extraction for this format is not implemented yet.",
            )
    except (
        pdfium.PdfiumError, SyntaxError, KeyError, RecursionError,
        Image.DecompressionBombError, Image.DecompressionBombWarning,
    ):
        raise ValueError("Could not read the document content") from None
    # Only a vision call on a standalone image can classify it as a photo.
    is_image = validation.format in {format.lower() for format in PHOTO_EXTENSIONS}
    kind = "photo" if is_image and pages[0].get("kind") == "photo" else "document"
    for page in pages:
        page.pop("kind", None)
        # PostgreSQL text cannot store NUL characters.
        page["text"] = str(page["text"]).replace("\x00", "")
    return StepResult(
        STEP, "succeeded", page_count=len(pages), sources=summary(pages), pages=pages,
        kind=kind,
    )
