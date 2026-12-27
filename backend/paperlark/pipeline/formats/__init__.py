"""Format registry: detection order and what each format supports in later steps."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from pypdf.errors import PdfReadError

from paperlark.pipeline.formats import image, pdf, text
from paperlark.pipeline.formats.base import Format, Identification, rejected

# ZIP-based office documents, told apart by extension; their content cannot be read yet.
OFFICE_MIME_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
}
IMAGES = frozenset(format.name for format in image.FORMATS)
FORMATS: dict[str, Format] = {
    format.name: format
    for format in (
        *image.FORMATS, pdf.FORMAT, text.PLAIN, text.HTML,
    )
}
# Exceptions that mean "these bytes cannot be parsed", whichever library raised them.
# Format modules turn library errors that would also signal bugs, such as KeyError
# or TypeError, into ValueError where the library raises them.
PARSE_ERRORS: tuple[type[BaseException], ...] = (
    PdfReadError, pdfium.PdfiumError, ValueError, SyntaxError,
    Image.DecompressionBombError, Image.DecompressionBombWarning,
)
ARCHIVES = (
    (b"7z\xbc\xaf\x27\x1c", "7z", "application/x-7z-compressed"),
    (b"Rar!\x1a\x07", "rar", "application/vnd.rar"),
    (b"\x1f\x8b", "gzip", "application/gzip"),
    (b"BZh", "bzip2", "application/x-bzip2"),
    (b"\xfd7zXZ\x00", "xz", "application/x-xz"),
    (b"\x28\xb5\x2f\xfd", "zstd", "application/zstd"),
)


def get(name: str | None) -> Format | None:
    return FORMATS.get(name or "")


def is_image(name: str | None) -> bool:
    return name in IMAGES


def identify(
    data: bytes, original_filename: str, max_bytes: int, library: str = "documents",
) -> Identification:
    """Identify the format and accept it only if every later step can read it.

    Paperlark rejects what it cannot understand rather than filing files it
    cannot name, describe, or find. The media library takes images only.
    """
    result = detect(data, original_filename, max_bytes)
    format = get(result.format)
    if result.accepted and (format is None or format.technical is None or format.content is None):
        return rejected(
            "unsupported_format", "The content of this format cannot be read yet.",
            result.format, result.mime_type,
        )
    if result.accepted and library == "photos" and not is_image(result.format):
        return rejected(
            "not_an_image", "The media library takes images only.", result.format, result.mime_type,
        )
    return result


def detect(data: bytes, original_filename: str, max_bytes: int) -> Identification:
    """The format from the bytes, with structure and resource limits checked."""
    if not data:
        return rejected("empty_file", "Empty files cannot be processed.")
    if len(data) > max_bytes:
        return rejected("file_size_limit", "File exceeds the configured size limit.")
    if data.startswith(b"%PDF-"):
        return pdf.validate(data)
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        extension = Path(original_filename).suffix.lower()
        mime_type = OFFICE_MIME_TYPES.get(extension)
        if mime_type is not None:
            return rejected(
                "unsupported_format",
                "Word, Excel, PowerPoint, and OpenOffice documents cannot be read yet.",
                extension[1:], mime_type,
            )
        return rejected("unsupported_archive", "Archive imports are not supported.", "zip", "application/zip")
    for signature, format, mime_type in ARCHIVES:
        if data.startswith(signature):
            return rejected("unsupported_archive", "Archive imports are not supported.", format, mime_type)
    if data[257:262] == b"ustar":
        return rejected("unsupported_archive", "Archive imports are not supported.", "tar", "application/x-tar")
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return rejected("unsupported_format", "Legacy compound documents, including MSG email, are not enabled.", "ole", "application/x-ole-storage")
    if data.startswith(b"{\\rtf"):
        return rejected("unsupported_format", "RTF processing is not enabled.", "rtf", "application/rtf")
    result = image.validate(data)
    return result if result is not None else text.validate(data)
