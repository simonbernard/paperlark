from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

StepStatus = Literal["pending", "succeeded", "failed", "skipped"]
PageSource = Literal["text_layer", "vision", "plain", "html"]
Kind = Literal["document", "photo"]
Library = Literal["documents", "photos"]


@dataclass(frozen=True)
class Upload:
    """Server-owned receipt issued only after durable upload completion."""

    id: UUID
    source: Path
    original_filename: str
    size_bytes: int
    declared_mime_type: str | None = None
    # Set for a new version of a known document.
    document_id: UUID | None = None
    expected_revision: int | None = None
    # Where a new file goes: its library, and the folder the user put it in
    # (none means the root), or the inbox to be named and filed automatically.
    library: Library | None = None
    folder_path: str | None = None
    inbox: bool = False
    # When the client last modified the file; a date for photos without one in the bytes.
    client_modified_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class ContentRef:
    """The stored original bytes an upload points to, with what is known about them."""

    id: UUID
    sha256: str
    archive_path: str
    size_bytes: int
    format: str
    mime_type: str
    kind: Kind | None = None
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


class PrerequisiteMissing(ValueError):
    """A step ran before the steps it depends on succeeded."""


class StaleRun(RuntimeError):
    """The caller lost its claim on the work; its result must not be stored."""


class StepError(RuntimeError):
    """A recorded step failure. `transient` failures may succeed when retried unchanged."""

    def __init__(self, run: StepRun, transient: bool) -> None:
        super().__init__(run.message or run.error_code or run.step)
        self.run = run
        self.transient = transient
