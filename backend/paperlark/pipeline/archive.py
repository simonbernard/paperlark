"""Reading and writing files in the hash archive; the database stays authoritative."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from paperlark.core.storage import StoredOriginal, store_original, write_once
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.store import PipelineStore, content_ref, require_content
from paperlark.pipeline.types import ContentRef, Upload

SHA256 = re.compile(r"[a-f0-9]{64}")


def file_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def archive_upload(data_dir: Path, upload: Upload, extension: str) -> StoredOriginal:
    """Store the upload's unchanged bytes; fail if the source changes meanwhile."""
    fd = os.open(upload.source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size != upload.size_bytes:
            raise ValueError("Upload changed before archiving")
        content = stream.read(upload.size_bytes + 1)
        if (
            len(content) != upload.size_bytes
            or file_identity(before) != file_identity(os.fstat(stream.fileno()))
        ):
            raise ValueError("Upload changed while reading")
        stored = store_original(data_dir, content, extension)
        if file_identity(before) != file_identity(upload.source.stat(follow_symlinks=False)):
            raise ValueError("Upload changed while archiving")
    return stored


def read_regular_file(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise ValueError("File is not a regular file within the size limit")
        content = stream.read(limit + 1)
        if (
            len(content) != before.st_size
            or file_identity(before) != file_identity(os.fstat(stream.fileno()))
        ):
            raise ValueError("File changed while reading")
    return content


def read_original(data_dir: Path, content: ContentRef) -> bytes:
    """Return the archived original after checking its reference, hash and size."""
    digest = content.sha256
    if (
        SHA256.fullmatch(digest) is None
        or re.fullmatch(
            rf"archive/{digest[:2]}/{digest}\.original\.[a-z0-9]+", content.archive_path
        ) is None
    ):
        raise ValueError("Invalid archived original reference")
    data = read_regular_file(data_dir / content.archive_path, content.size_bytes)
    if len(data) != content.size_bytes or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Archived original does not match the stored hash and size")
    return data


def read_upload(store: PipelineStore, incoming: Incoming, data_dir: Path, upload: Upload) -> bytes:
    """The upload's bytes: its incoming file, or the archived original once that is removed."""
    if upload.source.exists():
        incoming.verify(upload)
        return read_regular_file(upload.source, upload.size_bytes)
    with store.connection() as connection:
        content = content_ref(connection, upload.id)
    if content is None:
        raise FileNotFoundError("The upload's file is missing")
    return read_original(data_dir, content)


@dataclass(frozen=True)
class Original:
    content: ContentRef
    data: bytes


def load_original(store: PipelineStore, data_dir: Path, upload_id: UUID) -> Original:
    with store.connection() as connection:
        content = require_content(connection, upload_id)
    return Original(content, read_original(data_dir, content))


def preview_path(content: ContentRef, extension: str) -> str:
    return f"archive/{content.sha256[:2]}/{content.sha256}.technical-preview{extension}"


PREVIEW_TYPES = {".jpg": "image/jpeg", ".txt": "text/plain"}


def write_preview(data_dir: Path, content: ContentRef, extension: str, preview: bytes) -> str:
    if extension not in PREVIEW_TYPES:
        raise ValueError("Unsupported preview type")
    path = preview_path(content, extension)
    write_once(data_dir / path, preview)
    return path


MAX_PREVIEW_BYTES = 8 * 1024 * 1024


def read_preview(data_dir: Path, content: ContentRef) -> tuple[bytes, str]:
    """The content's own preview and its MIME type; other paths are refused."""
    path = content.preview_path or ""
    if SHA256.fullmatch(content.sha256) is None or path not in {
        preview_path(content, extension) for extension in PREVIEW_TYPES
    }:
        raise ValueError("Invalid preview reference")
    return (
        read_regular_file(data_dir / path, MAX_PREVIEW_BYTES),
        PREVIEW_TYPES[Path(path).suffix],
    )
