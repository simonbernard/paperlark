from __future__ import annotations

import io
import warnings
from collections.abc import Iterator
from contextlib import contextmanager

from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from paperlark.core.config import Settings
from paperlark.pipeline.formats import VISION_SIZE, jpeg_preview, recognized, rejected
from paperlark.pipeline.ingest import StepResult
from paperlark.pipeline.vision import vision_page

PHOTO_EXTENSIONS = {
    "JPEG": ".jpg",
    "MPO": ".mpo",
    "PNG": ".png",
    "HEIF": ".heif",
    "WEBP": ".webp",
    "TIFF": ".tiff",
    "GIF": ".gif",
    "BMP": ".bmp",
}
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000

register_heif_opener(thumbnails=False)


def validate(content: bytes) -> StepResult | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                format = image.format
                if format is None or format not in PHOTO_EXTENSIONS:
                    return rejected("unsupported_format", "Image format is not supported.")
                if len(content) > MAX_FILE_BYTES:
                    return rejected("file_size_limit", "Images exceed the 25 MiB limit.")
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    return rejected("pixel_limit", "Image exceeds the 32 megapixel limit.")
                image.verify()
                with Image.open(io.BytesIO(content)) as decoded:
                    decoded.load()
                mime_type = "image/heif" if format == "HEIF" else Image.MIME[format]
                return recognized(
                    format.lower(), mime_type,
                    "Primary image verified; other frames and extraction follow later.",
                )
    except UnidentifiedImageError:
        return None
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return rejected("pixel_limit", "Image exceeds safe pixel limits.")
    except (OSError, SyntaxError, ValueError):
        return rejected("invalid_image", "Image structure is damaged or invalid.")


@contextmanager
def open_image(content: bytes) -> Iterator[tuple[Image.Image, str]]:
    if len(content) > MAX_FILE_BYTES:
        raise ValueError("Image exceeds the 25 MiB limit")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(content)) as image:
            format = image.format
            if format is None or format not in PHOTO_EXTENSIONS:
                raise ValueError("Unsupported image format")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError("Image exceeds the 32 megapixel limit")
            yield image, format


def extract_technical(content: bytes) -> tuple[dict[str, object], bytes]:
    with open_image(content) as (image, format):
        metadata: dict[str, object] = {
            "format": format.lower(),
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "frame_count": getattr(image, "n_frames", 1),
            "preview_frame": 0,
        }
        exif = image.getexif()
        orientation = exif.get(274)
        if isinstance(orientation, int):
            metadata["orientation"] = orientation
        captured = exif.get(36867) or exif.get_ifd(ExifTags.IFD.Exif).get(36867)
        if isinstance(captured, str):
            metadata["captured_at_exif"] = captured[:100]
        with ImageOps.exif_transpose(image) as oriented:
            preview = jpeg_preview(oriented)
    return metadata, preview


def extract_content(content: bytes, settings: Settings) -> list[dict[str, object]]:
    """One vision call for the first frame: visible text plus a description."""
    with open_image(content) as (image, _format):
        with ImageOps.exif_transpose(image) as oriented:
            jpeg = jpeg_preview(oriented, VISION_SIZE)
    return [vision_page(settings, 1, jpeg)]
