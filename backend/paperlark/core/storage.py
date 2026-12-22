from __future__ import annotations

import fcntl
import hashlib
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_original(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != len(content):
            raise ValueError("Existing archive original has an invalid type or size")
        if stream.read(len(content) + 1) != content:
            raise ValueError("Existing archive original contains different bytes")


def write_once(path: Path, content: bytes, *, check_existing: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            name = temporary.name
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        try:
            os.link(name, path)
        except FileExistsError:
            if check_existing:
                verify_original(path, content)
    finally:
        if name is not None:
            os.unlink(name)
    sync_directory(path.parent)


@dataclass(frozen=True)
class StoredOriginal:
    sha256: str
    archive_path: Path
    size_bytes: int
    reused: bool


def store_original(data_dir: Path, content: bytes, extension: str) -> StoredOriginal:
    if re.fullmatch(r"\.[a-z0-9]+", extension) is None:
        raise ValueError("Invalid archive extension")
    digest = hashlib.sha256(content).hexdigest()
    folder = data_dir / "archive" / digest[:2]
    folder.mkdir(parents=True, exist_ok=True)
    sync_directory(data_dir)
    sync_directory(folder.parent)
    with (folder / f".{digest}.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        existing = sorted(folder.glob(f"{digest}.original.*"))
        for path in existing:
            verify_original(path, content)
        archive = existing[0] if existing else folder / f"{digest}.original{extension}"
        if not existing:
            write_once(archive, content)
        sync_directory(folder)
    return StoredOriginal(digest, archive.relative_to(data_dir), len(content), bool(existing))
