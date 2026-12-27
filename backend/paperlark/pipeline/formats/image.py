from __future__ import annotations

import io
import math
import re
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from email.utils import parsedate_to_datetime

from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from paperlark.pipeline.formats.base import (
    VISION_SIZE, Extracted, Format, Identification, Technical, jpeg_preview, recognized, rejected,
)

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
MAX_FILE_BYTES = 50 * 1024 * 1024
# Enough for 200 MP phone cameras; decoding one takes about 600 MB of memory.
MAX_IMAGE_PIXELS = 210_000_000
# Formats whose frames are pages, as in scans and faxes. Other frames are
# animation (GIF, WebP), the second view of a stereo pair (MPO), or depth maps
# and bursts (HEIF): there the first frame is the image.
PAGED = frozenset({"TIFF"})
MAX_PAGES = 200
EXIF_DATETIME_ORIGINAL = 36867
EXIF_ORIENTATION = 274
# Capture dates outside EXIF, e.g. in screenshots: XMP properties and PNG text chunks.
XMP_DATE = re.compile(
    r"(?:exif:DateTimeOriginal|photoshop:DateCreated|xmp:CreateDate)\s*(?:=\s*\"|>)\s*([^\"<]+)"
)
PNG_DATE_KEYS = ("Creation Time", "creation_time", "CreationTime")

register_heif_opener(thumbnails=False)
# Pillow warns above its own, lower bomb limit; ours is checked explicitly.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def validate(content: bytes) -> Identification | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                format = image.format
                if format is None or format not in PHOTO_EXTENSIONS:
                    return rejected("unsupported_format", "Image format is not supported.")
                if len(content) > MAX_FILE_BYTES:
                    return rejected(
                        "file_size_limit", f"Images exceed the {MAX_FILE_BYTES // 2**20} MiB limit.",
                    )
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    return rejected(
                        "pixel_limit",
                        f"Image exceeds the {MAX_IMAGE_PIXELS // 1_000_000} megapixel limit.",
                    )
                pages = page_count(image, format)
                if pages > MAX_PAGES:
                    return rejected("page_limit", f"Image exceeds the {MAX_PAGES}-page limit.")
                image.verify()
                with Image.open(io.BytesIO(content)) as decoded:
                    for _page in frames(decoded, format):
                        if decoded.width * decoded.height > MAX_IMAGE_PIXELS:
                            return rejected(
                                "pixel_limit",
                                f"A page exceeds the {MAX_IMAGE_PIXELS // 1_000_000} megapixel limit.",
                            )
                        decoded.load()
                mime_type = "image/heif" if format == "HEIF" else Image.MIME[format]
                return recognized(
                    format.lower(), mime_type,
                    f"All {pages} pages verified." if pages > 1 else "Primary image verified.",
                )
    except UnidentifiedImageError:
        return None
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return rejected("pixel_limit", "Image exceeds safe pixel limits.")
    except (OSError, SyntaxError, ValueError):
        return rejected("invalid_image", "Image structure is damaged or invalid.")


def page_count(image: Image.Image, format: str) -> int:
    return getattr(image, "n_frames", 1) if format in PAGED else 1


def frames(image: Image.Image, format: str) -> Iterator[int]:
    """Move to each page in turn and yield its number from 1; others have one page."""
    for index in range(page_count(image, format)):
        image.seek(index)
        yield index + 1


@contextmanager
def open_image(content: bytes) -> Iterator[tuple[Image.Image, str]]:
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"Image exceeds the {MAX_FILE_BYTES // 2**20} MiB limit")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(content)) as image:
            format = image.format
            if format is None or format not in PHOTO_EXTENSIONS:
                raise ValueError("Unsupported image format")
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"Image exceeds the {MAX_IMAGE_PIXELS // 1_000_000} megapixel limit")
            yield image, format


def parse_exif_datetime(value: str) -> datetime | None:
    """The capture time, unless missing or a placeholder such as 0000:00:00."""
    try:
        parsed = datetime.strptime(value.strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    return parsed if parsed.year >= 1800 else None


def parse_metadata_datetime(value: str) -> datetime | None:
    """An EXIF, ISO 8601, or RFC 1123 date, as found in XMP and PNG text chunks.

    Like EXIF dates, it is the local time the value states; an offset is dropped
    so the day does not shift to UTC.
    """
    value = value.strip("\x00 ")
    parsed = parse_exif_datetime(value)
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            try:
                parsed = parsedate_to_datetime(value)
            except (TypeError, ValueError, IndexError):
                return None
    return parsed.replace(tzinfo=None) if parsed.year >= 1800 else None


def metadata_date(image: Image.Image) -> tuple[str, datetime] | None:
    """The capture date from XMP or PNG text, with the raw value; None if absent."""
    candidates: list[str] = []
    xmp = image.info.get("XML:com.adobe.xmp") or image.info.get("xmp")
    if isinstance(xmp, bytes):
        xmp = xmp.decode("utf-8", "replace")
    if isinstance(xmp, str):
        candidates.extend(XMP_DATE.findall(xmp))
    texts = getattr(image, "text", None) or {}
    candidates.extend(str(texts[key]) for key in PNG_DATE_KEYS if key in texts)
    for value in candidates:
        parsed = parse_metadata_datetime(value)
        if parsed is not None:
            return value[:100], parsed
    return None


def gps_position(exif: Image.Exif) -> dict[str, float] | None:
    """Latitude and longitude in degrees from EXIF GPS data; None if absent or invalid,
    as with cameras that write empty or NaN coordinates."""
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)

    def degrees(value: object, reference: object, negative: str) -> float | None:
        try:
            whole, minutes, seconds = (float(part) for part in value)  # type: ignore[union-attr]
        except (TypeError, ValueError, ZeroDivisionError):
            return None
        result = whole + minutes / 60 + seconds / 3600
        if not math.isfinite(result):
            return None
        return -result if str(reference).strip("\x00 ").upper() == negative else result

    latitude = degrees(gps.get(2), gps.get(1), "S")
    longitude = degrees(gps.get(4), gps.get(3), "W")
    if latitude is None or longitude is None or abs(latitude) > 90 or abs(longitude) > 180:
        return None
    return {"latitude": round(latitude, 5), "longitude": round(longitude, 5)}


def technical(content: bytes) -> Technical:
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
        orientation = exif.get(EXIF_ORIENTATION)
        if isinstance(orientation, int):
            metadata["orientation"] = orientation
        if (position := gps_position(exif)) is not None:
            metadata["gps"] = position
        captured = (
            exif.get(EXIF_DATETIME_ORIGINAL)
            or exif.get_ifd(ExifTags.IFD.Exif).get(EXIF_DATETIME_ORIGINAL)
        )
        captured_at = None
        if isinstance(captured, str):
            metadata["captured_at_exif"] = captured[:100]
            captured_at = parse_exif_datetime(captured)
        if captured_at is None and (found := metadata_date(image)) is not None:
            metadata["captured_at_metadata"], captured_at = found
        with ImageOps.exif_transpose(image) as oriented:
            preview = jpeg_preview(oriented)
    return Technical(metadata, preview, ".jpg", captured_at)


def content(data: bytes) -> Extracted:
    """Each oriented page for a vision call: the first frame, or every page of a TIFF.

    Photos are described from the first page only.
    """
    images = []
    with open_image(data) as (image, format):
        if page_count(image, format) > MAX_PAGES:
            raise ValueError(f"Image exceeds the {MAX_PAGES}-page limit")
        for number in frames(image, format):
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError(f"A page exceeds the {MAX_IMAGE_PIXELS // 1_000_000} megapixel limit")
            with ImageOps.exif_transpose(image) as oriented:
                images.append((number, jpeg_preview(oriented, VISION_SIZE)))
    return Extracted(images=tuple(images))


FORMATS = tuple(
    Format(name.lower(), extension, technical, content)
    for name, extension in PHOTO_EXTENSIONS.items()
)
