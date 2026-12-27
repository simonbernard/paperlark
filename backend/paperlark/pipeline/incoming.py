"""Incoming upload files: location, per-upload lock, removal, and quarantine.

An upload's file stays in `uploads/<id>/source` until its original is archived;
then it is removed. A rejected or finally failed upload moves to
`failed/uploads/<id>/` instead, never overwriting anything there.
"""

from __future__ import annotations

import fcntl
import os
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from paperlark.core.storage import sync_directory
from paperlark.pipeline.types import Upload

LOCKS = ".locks"


def last_change(directory: Path) -> float:
    """Newest change of the directory or its files; a transfer in progress counts as recent."""
    times = [directory.stat().st_mtime]
    times.extend(entry.stat().st_mtime for entry in directory.iterdir() if entry.is_file())
    return max(times)


class Incoming:
    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "uploads"
        self.failed_root = data_dir / "failed" / "uploads"

    def directory(self, upload_id: UUID) -> Path:
        received = self.root / str(upload_id)
        failed = self.failed_root / str(upload_id)
        if received.exists() and failed.exists():
            raise ValueError("Upload exists in both received and failed storage")
        return failed if failed.exists() else received

    def source(self, upload_id: UUID) -> Path:
        return self.directory(upload_id) / "source"

    def verify(self, upload: Upload) -> None:
        """The upload's file is still the completed upload: a regular file of its size."""
        fd = os.open(upload.source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Completed upload is not a regular file")
            if info.st_size != upload.size_bytes:
                raise ValueError("Completed upload size does not match its receipt")
        finally:
            os.close(fd)

    @contextmanager
    def lock(self, upload_id: UUID) -> Iterator[None]:
        """Serialize steps of one upload.

        Uploads with the same first two ID characters share a lock file, so the
        number of lock files is bounded and they never need to be removed.
        """
        folder = self.root / LOCKS
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{str(upload_id)[:2]}.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield

    def remove(self, upload_id: UUID) -> None:
        """Remove the files of an upload whose original is archived or that was never registered."""
        directory = self.root / str(upload_id)
        if not directory.exists():
            return
        for name in ("source", "source.part"):
            (directory / name).unlink(missing_ok=True)
        directory.rmdir()
        sync_directory(self.root)

    def quarantine(self, upload_id: UUID) -> None:
        """Move a rejected or finally failed upload to failed storage once, never overwriting."""
        source = self.directory(upload_id)
        if source.parent == self.failed_root or not source.exists():
            return
        self.failed_root.mkdir(parents=True, exist_ok=True)
        sync_directory(self.failed_root.parent.parent)
        sync_directory(self.failed_root.parent)
        target = self.failed_root / str(upload_id)
        if target.exists():
            raise FileExistsError("Failed upload destination already exists")
        source.rename(target)
        sync_directory(self.failed_root)
        sync_directory(self.root)

    def waiting(self, older_than_seconds: float) -> list[UUID]:
        """Uploads whose file is still incoming and was last changed long enough ago."""
        if not self.root.exists():
            return []
        limit = time.time() - older_than_seconds
        found = []
        for entry in self.root.iterdir():
            try:
                upload_id = UUID(entry.name)
            except ValueError:
                continue
            if entry.is_dir() and not entry.is_symlink() and last_change(entry) < limit:
                found.append(upload_id)
        return found
