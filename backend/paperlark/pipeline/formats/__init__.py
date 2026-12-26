"""Format registry: detection order and what each format supports in later steps."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from pypdf.errors import PdfReadError

from paperlark.pipeline.formats import image, pdf, text
from paperlark.pipeline.formats.base import Format, Identification, recognized, rejected

# ZIP-based office documents are recognized by extension only and not yet processed.
DOCUMENT_MIME_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
}
FORMATS: dict[str, Format] = {
    format.name: format
    for format in (
        *image.FORMATS, pdf.FORMAT, text.PLAIN, text.HTML,
        *(Format(extension[1:], extension) for extension in DOCUMENT_MIME_TYPES),
    )
}
# Exceptions that mean "these bytes cannot be parsed", whichever library raised them.
PARSE_ERRORS: tuple[type[BaseException], ...] = (
    PdfReadError, pdfium.PdfiumError, ValueError, SyntaxError, KeyError, TypeError,
    RecursionError, Image.DecompressionBombError, Image.DecompressionBombWarning,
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


def identify(data: bytes, original_filename: str, max_bytes: int) -> Identification:
    """Identify the format from the bytes and check structure and resource limits."""
    if not data:
        return rejected("empty_file", "Empty files cannot be processed.")
    if len(data) > max_bytes:
        return rejected("file_size_limit", "File exceeds the configured size limit.")
    if data.startswith(b"%PDF-"):
        return pdf.validate(data)
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        extension = Path(original_filename).suffix.lower()
        mime_type = DOCUMENT_MIME_TYPES.get(extension)
        if mime_type is not None:
            return recognized(
                extension[1:], mime_type,
                "ZIP-based document identified by extension only; contents are not inspected or validated.",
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
