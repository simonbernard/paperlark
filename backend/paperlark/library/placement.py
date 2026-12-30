"""Where a new upload goes and what it is called, for each library.

The register steps load their input and call `decide_document` or
`decide_photo`; the rules live here so the pipeline and the library place
documents the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection

from paperlark.library import documents, folders
from paperlark.library.documents import Library

Row = dict[str, Any]


@dataclass(frozen=True)
class PlacementInput:
    folder_path: str | None
    inbox: bool
    original_filename: str
    uploaded_at: datetime
    client_modified_at: datetime | None
    # The upload replaces this document's content, or was already registered as it.
    target_document_id: UUID | None
    registered_document_id: UUID | None
    # The name the document facts propose; photos have none.
    proposed_filename: str | None
    captured_at: datetime | None
    # The date the document states, from its facts; documents only.
    document_date: date | None = None


@dataclass(frozen=True)
class Placement:
    action: Literal["create", "keep", "update"]
    library: Library | None = None
    filename: str | None = None
    folder_path: str | None = None
    inbox: bool = False
    taken_on: date | None = None
    # Photos from the inbox go into the date folder of the day they were taken.
    into_date_folder: bool = False


def base_name(filename: str) -> str:
    """The client's file name without any path; a fallback if nothing usable is left."""
    name = PurePosixPath(filename.replace("\\", "/")).name.strip()
    return name if documents.valid_name(name) else "document"


def taken_on(input: PlacementInput) -> date:
    """The day a photo was taken: from its metadata, else the client's file time, else the upload."""
    return (input.captured_at or input.client_modified_at or input.uploaded_at).date()


def dated(name: str, input: PlacementInput) -> str:
    """A proposed name starts with a date: the document's own from its facts, else
    the upload day. The facts' name has none; the upload day is the upload's, not
    the content's, so the date is added here."""
    day = input.document_date or input.uploaded_at.date()
    named = f"{day.isoformat()} {name}"
    return named if documents.valid_name(named) else name


def known(input: PlacementInput) -> Placement | None:
    """An update of a known document, or a document this run registered or moved already."""
    if input.target_document_id is not None:
        return Placement("update")
    if input.registered_document_id is not None:
        return Placement("keep")
    return None


def decide_document(input: PlacementInput) -> Placement:
    """In the folder the user named, else the root; the inbox names and files it."""
    proposed = dated(input.proposed_filename, input) if input.inbox and input.proposed_filename else None
    return known(input) or Placement(
        "create", "documents", proposed or base_name(input.original_filename), input.folder_path,
        input.inbox,
    )


def decide_photo(input: PlacementInput) -> Placement:
    """Photos keep the name they were uploaded with, also from the inbox.

    They lie in the folder the user named; from the inbox, in the date folder of
    the day they were taken; otherwise in the root, like documents. A date
    folder the user named sets that month.
    """
    day = taken_on(input)
    return known(input) or Placement(
        "create", "photos", base_name(input.original_filename), input.folder_path,
        taken_on=day if input.folder_path is None else documents.day_in(input.folder_path, day),
        into_date_folder=input.inbox and input.folder_path is None,
    )


def location(connection: Connection[Row], document: documents.Document) -> str:
    """Where the document is now, for display: folders, root, inbox, or trash."""
    if document.deleted_at is not None:
        return "trash"
    if document.inbox:
        return "inbox"
    paths = {folder.id: folder.path for folder in folders.all_folders(connection)}
    current = sorted(paths[item] for item in documents.active_folder_ids(connection, document.id))
    return ", ".join(current) if current else "root"
