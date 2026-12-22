from __future__ import annotations

from pathlib import Path

from paperlark.pipeline.formats import DOCUMENT_MIME_TYPES, MAX_INPUT_BYTES, recognized, rejected
from paperlark.pipeline.formats import image, pdf, text
from paperlark.pipeline.ingest import StepResult


def validate_file(source: Path, original_filename: str | None = None) -> StepResult:
    with source.open("rb") as stream:
        data = stream.read(MAX_INPUT_BYTES + 1)
    if not data:
        return rejected("empty_file", "Empty files cannot be processed.")
    if len(data) > MAX_INPUT_BYTES:
        return rejected("file_size_limit", "File exceeds the 50 MiB limit.")
    if data.startswith(b"%PDF-"):
        return pdf.validate(data)
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        extension = Path(source.name if original_filename is None else original_filename).suffix.lower()
        mime_type = DOCUMENT_MIME_TYPES.get(extension)
        if mime_type is not None:
            return recognized(
                extension[1:], mime_type,
                "ZIP-based document identified by extension only; contents are not inspected or validated.",
            )
        return rejected("unsupported_archive", "Archive imports are not supported.", "zip", "application/zip")
    archives = (
        (b"7z\xbc\xaf\x27\x1c", "7z", "application/x-7z-compressed"),
        (b"Rar!\x1a\x07", "rar", "application/vnd.rar"),
        (b"\x1f\x8b", "gzip", "application/gzip"),
        (b"BZh", "bzip2", "application/x-bzip2"),
        (b"\xfd7zXZ\x00", "xz", "application/x-xz"),
        (b"\x28\xb5\x2f\xfd", "zstd", "application/zstd"),
    )
    for signature, format, mime_type in archives:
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
