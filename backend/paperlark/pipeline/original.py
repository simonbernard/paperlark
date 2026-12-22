from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from paperlark.core.storage import store_original
from paperlark.pipeline.formats.image import PHOTO_EXTENSIONS
from paperlark.pipeline.ingest import PipelineContext, StepResult
from paperlark.pipeline.formats import DOCUMENT_MIME_TYPES, MAX_INPUT_BYTES

ORIGINAL_EXTENSIONS = {
    "pdf": ".pdf",
    "text": ".txt",
    "html": ".html",
    **{format.lower(): extension for format, extension in PHOTO_EXTENSIONS.items()},
    **{extension[1:]: extension for extension in DOCUMENT_MIME_TYPES},
}


def file_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def archive_original(context: PipelineContext) -> StepResult:
    upload = context.upload
    validation = context.validation
    if upload is None or context.data_dir is None:
        raise ValueError("A completed upload and archive data directory are required")
    if (
        validation is None or validation.step != "identify_and_validate"
        or validation.status != "succeeded"
    ):
        raise ValueError("Successful format validation is required before archiving")
    extension = ORIGINAL_EXTENSIONS.get(validation.format or "")
    if extension is None:
        raise ValueError("Validated format has no archive extension")

    fd = os.open(context.source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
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
        stored = store_original(context.data_dir, content, extension)
        if file_identity(before) != file_identity(context.source.stat(follow_symlinks=False)):
            raise ValueError("Upload changed while archiving")

    return StepResult(
        "hash_and_store_original", "succeeded",
        sha256=stored.sha256,
        archive_path=str(stored.archive_path),
        size_bytes=stored.size_bytes,
        reused=stored.reused,
    )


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


def read_archived_original(context: PipelineContext) -> bytes:
    """Return the archived original after checking prerequisites, hash and size."""
    original, validation = context.original, context.validation
    if (
        context.data_dir is None or context.upload is None
        or original is None or original.step != "hash_and_store_original"
        or original.status != "succeeded"
        or validation is None or validation.step != "identify_and_validate"
        or validation.status != "succeeded"
    ):
        raise ValueError("Successful validation and original storage are required")
    digest = original.sha256 or ""
    relative = original.archive_path or ""
    if (
        re.fullmatch(r"[a-f0-9]{64}", digest) is None
        or re.fullmatch(
            rf"archive/{digest[:2]}/{digest}\.original\.[a-z0-9]+", relative
        ) is None
    ):
        raise ValueError("Invalid archived original reference")
    content = read_regular_file(context.data_dir / relative, MAX_INPUT_BYTES)
    if len(content) != original.size_bytes or hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("Archived original does not match the stored hash and size")
    return content
