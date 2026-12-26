"""Step 7: register the upload as a document in its library, folder, root, or inbox."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection

from paperlark.library import changes, documents, folders
from paperlark.pipeline.formats.image import PHOTO_EXTENSIONS
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, require_content
from paperlark.pipeline.types import Kind, Library, StepRun

# Formats whose kind only the vision model guesses; all others are documents.
IMAGE_FORMATS = {name.lower() for name in PHOTO_EXTENSIONS}
# An image the model calls a photo is certainly one if it shows at most this much text.
PHOTO_TEXT_LIMIT = 200


@dataclass(frozen=True)
class RegisterInput:
    library: Library | None
    folder_path: str | None
    inbox: bool
    original_filename: str
    uploaded_at: datetime
    client_modified_at: datetime | None
    document_id: UUID | None
    expected_revision: int | None
    format: str
    kind: Kind | None
    proposed_filename: str | None
    captured_at: datetime | None
    text_length: int


@dataclass(frozen=True)
class Registration:
    action: Literal["create", "keep", "update"]
    library: Library | None = None
    filename: str | None = None
    folder_path: str | None = None
    inbox: bool = False
    taken_on: date | None = None


def library_for(input: RegisterInput) -> Library:
    """The chosen library; an inbox sorts by content, the same way in both inboxes.

    Documents (any non-image, or an image the vision model sees as a document)
    go to the documents, certain photos to the media library; otherwise the
    chosen library stays.
    """
    library = input.library or "documents"
    if not input.inbox:
        return library
    is_image = input.format in IMAGE_FORMATS
    if not is_image or input.kind == "document":
        return "documents"
    if input.kind == "photo" and input.text_length <= PHOTO_TEXT_LIMIT:
        return "photos"
    return library


def base_name(filename: str) -> str:
    """The client's file name without any path; a fallback if nothing usable is left."""
    name = PurePosixPath(filename.replace("\\", "/")).name.strip()
    return name if documents.valid_name(name) else "document"


def decide(input: RegisterInput) -> Registration:
    if input.expected_revision is not None:
        return Registration("update")
    if input.document_id is not None:
        return Registration("keep")
    library = library_for(input)
    # Inbox files are named by step 6; everything else keeps the user's name.
    filename = (input.proposed_filename if input.inbox else None) or base_name(input.original_filename)
    if library == "photos":
        taken = (input.captured_at or input.client_modified_at or input.uploaded_at).date()
        return Registration("create", library, filename, taken_on=taken)
    return Registration(
        "create", library, filename, None if input.inbox else input.folder_path, input.inbox,
    )


class RegistrationSummary(Summary):
    document_id: str
    library: Library
    filename: str
    location: str
    kept: bool


class RegisterDocument(Step[RegisterInput, Registration]):
    name = "register_document"
    requires = ("extract_facts",)
    failure = ("registration_failed", "Could not register the document")
    summary = RegistrationSummary

    def load(self, context: StepContext) -> RegisterInput:
        with context.store.connection() as connection:
            row = connection.execute(
                """
                SELECT u.library, u.folder_path, u.inbox, u.original_filename, u.created_at,
                       u.client_modified_at,
                       u.document_id, u.expected_revision, c.format, c.kind,
                       c.proposed_filename, c.captured_at,
                       (SELECT coalesce(sum(length(btrim(text))), 0) FROM content_pages
                        WHERE content_id = c.id) AS text_length
                FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
                WHERE u.id = %s
                """,
                (context.upload.id,),
            ).fetchone()
        if row is None:
            raise ValueError("Registering a document requires a stored original")
        return RegisterInput(
            library=row["library"], folder_path=row["folder_path"], inbox=row["inbox"],
            original_filename=row["original_filename"], uploaded_at=row["created_at"],
            client_modified_at=row["client_modified_at"], document_id=row["document_id"], expected_revision=row["expected_revision"],
            format=row["format"], kind=row["kind"], proposed_filename=row["proposed_filename"],
            captured_at=row["captured_at"], text_length=row["text_length"],
        )

    def run(self, context: StepContext, input: RegisterInput) -> Registration:
        return decide(input)

    def lock(self, connection: Connection[Row]) -> None:
        changes.lock(connection)

    def save(self, connection: Connection[Row], context: StepContext, output: Registration) -> StepRun:
        content = require_content(connection, context.upload.id)
        upload = connection.execute(
            "SELECT document_id, expected_revision FROM uploads WHERE id = %s FOR UPDATE",
            (context.upload.id,),
        ).fetchone()
        assert upload is not None
        if output.action == "update":
            document = documents.replace_content(
                connection, upload["document_id"], content.id, upload["expected_revision"],
            )
        elif upload["document_id"] is not None:
            # Registered by an earlier run of this upload; never twice.
            document = documents.get(connection, upload["document_id"], include_deleted=True)
        else:
            assert output.library is not None and output.filename is not None
            folder_id = (
                folders.ensure_path(connection, output.folder_path).id
                if output.folder_path is not None else None
            )
            document = documents.create(
                connection, content.id, output.library, output.filename,
                inbox=output.inbox, taken_on=output.taken_on, folder_id=folder_id,
            )
            connection.execute(
                "UPDATE uploads SET document_id = %s, updated_at = now() WHERE id = %s",
                (document.id, context.upload.id),
            )
            document = documents.get(connection, document.id)
        return self.succeeded(
            document_id=str(document.id), library=document.library,
            filename=document.filename, location=location(connection, document),
            kept=output.action != "create",
        )

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        row = connection.execute(
            "SELECT document_id FROM uploads WHERE id = %s", (upload_id,),
        ).fetchone()
        if row is None or row["document_id"] is None:
            return {}
        try:
            document = documents.get(connection, row["document_id"], include_deleted=True)
        except documents.DocumentNotFound:
            return {}
        return {"filename": document.filename, "location": location(connection, document)}


def location(connection: Connection[Row], document: documents.Document) -> str:
    """Where the document is now, for display: folders, root, inbox, month, or trash."""
    if document.deleted_at is not None:
        return "trash"
    if document.library == "photos":
        assert document.taken_on is not None
        return document.taken_on.strftime("%Y/%Y-%m")
    if document.inbox:
        return "inbox"
    paths = {folder.id: folder.path for folder in folders.all_folders(connection)}
    current = sorted(paths[item] for item in documents.active_folder_ids(connection, document.id))
    return ", ".join(current) if current else "root"
