from __future__ import annotations

import io

from PIL import Image

from paperlark.pipeline.ingest import StepResult

MAX_INPUT_BYTES = 50 * 1024 * 1024
PREVIEW_SIZE = 1600
VISION_SIZE = 2048
DOCUMENT_MIME_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
}


def rejected(code: str, message: str, format: str | None = None,
             mime_type: str | None = None) -> StepResult:
    return StepResult("identify_and_validate", "failed", format, mime_type, code, message)


def recognized(format: str, mime_type: str, message: str | None = None) -> StepResult:
    return StepResult("identify_and_validate", "succeeded", format, mime_type, message=message)


def jpeg_preview(image: Image.Image, size: int = PREVIEW_SIZE) -> bytes:
    with image.convert("RGB") as preview:
        preview.thumbnail((size, size))
        buffer = io.BytesIO()
        preview.save(buffer, format="JPEG")
        return buffer.getvalue()
