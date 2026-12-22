from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Literal

from paperlark.pipeline.ingest import PipelineContext, StepResult

STEP = "place_document"
MAX_NAME = 255


@dataclass(frozen=True)
class PlacementInput:
    """Facts step 7 needs to give an upload a location."""

    kind: Literal["document", "photo"]
    partner_name: str | None
    document_date: date | None
    uploaded_at: datetime
    filename: str
    # Location of the document this upload already belongs to, if any.
    folder: str | None = None
    current_filename: str | None = None


def folder_for(placement: PlacementInput) -> str:
    """Partner / year for documents, year for photos; relative to the root of the kind."""
    year = str((placement.document_date or placement.uploaded_at.date()).year)
    if placement.kind == "photo" or not placement.partner_name:
        return year
    return f"{placement.partner_name}/{year}"


def unique_filename(filename: str, taken: set[str]) -> str:
    """Append " (2)", " (3)", … before the extension until the name is free."""
    if filename.lower() not in taken:
        return filename
    path = PurePosixPath(filename)
    stem, suffix = (path.stem, path.suffix) if path.stem else (filename, "")
    number = 2
    while True:
        marker = f" ({number})"
        candidate = f"{stem[: MAX_NAME - len(marker) - len(suffix)].rstrip()}{marker}{suffix}"
        if candidate.lower() not in taken:
            return candidate
        number += 1


def place(context: PipelineContext) -> StepResult:
    placement = context.placement_input
    if placement is None:
        raise ValueError("Placement input is required")
    if placement.folder is not None and placement.current_filename is not None:
        # A known document keeps its location; only its content may change.
        location = {"folder": placement.folder, "filename": placement.current_filename, "kept": True}
    else:
        location = {"folder": folder_for(placement), "filename": placement.filename, "kept": False}
    return StepResult(STEP, "succeeded", kind=placement.kind, location=location)
