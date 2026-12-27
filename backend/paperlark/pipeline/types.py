from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from paperlark.library.documents import Library
from paperlark.library.folders import valid_path

StepStatus = Literal["pending", "succeeded", "failed", "skipped"]
PageSource = Literal["text_layer", "vision", "plain", "html"]
Origin = Literal["upload", "move"]


@dataclass(frozen=True)
class UploadTarget:
    """Where an upload goes: a new file in a library, or new content of a known document.

    A new file names its library and goes to an existing folder of that library,
    or to the inbox (documents are then named and filed automatically). Without
    either, a document lies in the root and a photo in its date folder. An
    update names the document and the revision the client last saw; it runs
    the pipeline of the document's library, which the server fills in.
    """

    library: Library | None = None
    folder_path: str | None = None
    inbox: bool = False
    document_id: UUID | None = None
    expected_revision: int | None = None

    @property
    def is_update(self) -> bool:
        return self.document_id is not None

    def validate(self) -> None:
        """Raise ValueError with a message for the client if the target is inconsistent."""
        if (self.document_id is None) != (self.expected_revision is None):
            raise ValueError("document_id and expected_revision belong together")
        if self.expected_revision is not None and self.expected_revision < 1:
            raise ValueError("Expected revision must be positive")
        if self.is_update and (self.library is not None or self.folder_path is not None or self.inbox):
            raise ValueError("Updates keep their library and folders")
        if not self.is_update and self.library is None:
            raise ValueError("New uploads need a library")
        if self.folder_path is not None and self.inbox:
            raise ValueError("A file goes either into a folder or into the inbox")
        if self.folder_path is not None and not valid_path(self.folder_path):
            raise ValueError("Invalid target folder")


@dataclass(frozen=True)
class Upload:
    """One pipeline run: a received file (a receipt issued only after durable
    upload completion), or a document moved to the other library."""

    id: UUID
    source: Path
    original_filename: str
    size_bytes: int
    declared_mime_type: str | None = None
    target: UploadTarget = UploadTarget(library="documents")
    # When the client last modified the file; a date for photos without one in the bytes.
    client_modified_at: datetime | None = None
    created_at: datetime | None = None
    origin: Origin = "upload"

    @property
    def library(self) -> Library:
        """The library whose pipeline runs."""
        assert self.target.library is not None
        return self.target.library


@dataclass(frozen=True)
class ContentRef:
    """The stored original bytes an upload points to, with what is known about them."""

    id: UUID
    sha256: str
    archive_path: str
    size_bytes: int
    format: str
    mime_type: str
    technical: Mapping[str, Any] | None = None
    preview_path: str | None = None
    captured_at: datetime | None = None


@dataclass(frozen=True)
class Page:
    page: int
    text: str
    source: PageSource
    description: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class StepRun:
    """One step's latest outcome for an upload, as logged in step_runs."""

    step: str
    status: StepStatus
    summary: Mapping[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    message: str | None = None

    def as_dict(self) -> dict[str, Any]:
        values = {
            "step": self.step, "status": self.status, **self.summary,
            "error_code": self.error_code, "message": self.message,
        }
        return {key: value for key, value in values.items() if value is not None}


class UploadNotFound(LookupError):
    """No upload with this ID is registered."""


class StepFailed(ValueError):
    """The input cannot be processed by this step; retrying unchanged input fails again."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class StepNotFound(LookupError):
    """The step is not part of the run's pipeline."""


class PrerequisiteMissing(ValueError):
    """A step ran before the steps it depends on succeeded."""


class StepError(RuntimeError):
    """A recorded step failure. `transient` failures may succeed when retried unchanged."""

    def __init__(self, run: StepRun, transient: bool) -> None:
        super().__init__(run.message or run.error_code or run.step)
        self.run = run
        self.transient = transient
