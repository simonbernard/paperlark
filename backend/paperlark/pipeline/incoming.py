"""Incoming upload files: location, per-upload lock, and quarantine of rejected uploads."""

from __future__ import annotations

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from paperlark.core.storage import sync_directory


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

    def relative_directory(self, upload_id: UUID) -> str:
        return str(self.directory(upload_id).relative_to(self.root.parent))

    @contextmanager
    def lock(self, upload_id: UUID) -> Iterator[None]:
        """Serialize steps of one upload; the lock moves along with a quarantined directory."""
        with (self.directory(upload_id) / ".lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield

    def quarantine(self, upload_id: UUID) -> None:
        """Move a rejected upload to failed storage once, never overwriting."""
        source = self.directory(upload_id)
        if source.parent == self.failed_root:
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
