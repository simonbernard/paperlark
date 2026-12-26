from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from PIL import Image

from paperlark.pipeline.types import Page

PREVIEW_SIZE = 1600
VISION_SIZE = 2048


@dataclass(frozen=True)
class Identification:
    """What step 2 learned about the bytes; `error_code` marks a rejection."""

    format: str | None = None
    mime_type: str | None = None
    error_code: str | None = None
    message: str | None = None

    @property
    def accepted(self) -> bool:
        return self.error_code is None


def rejected(code: str, message: str, format: str | None = None,
             mime_type: str | None = None) -> Identification:
    return Identification(format, mime_type, code, message)


def recognized(format: str, mime_type: str, message: str | None = None) -> Identification:
    return Identification(format, mime_type, message=message)


@dataclass(frozen=True)
class Technical:
    metadata: dict[str, object]
    preview: bytes
    preview_extension: str
    captured_at: datetime | None = None


@dataclass(frozen=True)
class Extracted:
    """Pages read directly, plus rendered page images that need a vision model."""

    pages: tuple[Page, ...] = ()
    images: tuple[tuple[int, bytes], ...] = ()
    # Only a standalone image may turn out to be a photo rather than a document.
    may_be_photo: bool = False


@dataclass(frozen=True)
class Format:
    """Everything the pipeline does differently for one format."""

    name: str
    archive_extension: str
    technical: Callable[[bytes, str], Technical] | None = None
    content: Callable[[bytes], Extracted] | None = None


def jpeg_preview(image: Image.Image, size: int = PREVIEW_SIZE) -> bytes:
    with image.convert("RGB") as preview:
        preview.thumbnail((size, size))
        buffer = io.BytesIO()
        preview.save(buffer, format="JPEG")
        return buffer.getvalue()
