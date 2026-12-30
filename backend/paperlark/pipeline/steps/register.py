"""Registering a run as a document of its library; each library decides placement its own way.

A new file becomes a document, an update gives a known document new content,
and a move run finds its document already moved. In every case the run's
analysis becomes the document's current one, unless the document changed
meanwhile so that the analysis no longer fits it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar
from uuid import UUID

from psycopg import Connection

from paperlark.library import changes, documents, folders, placement
from paperlark.library.placement import Placement, PlacementInput
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, require_content
from paperlark.pipeline.types import Library, StepFailed, StepRun

SUPERSEDED = "The document changed meanwhile; this analysis is not used."


class RegistrationSummary(Summary):
    document_id: str
    library: Library
    filename: str
    location: str
    kept: bool


class RegisterStep(Step[PlacementInput, Placement]):
    library: ClassVar[Library]
    decide: ClassVar[Callable[[PlacementInput], Placement]]
    failure = ("registration_failed", "Could not register the document")
    summary = RegistrationSummary

    def load(self, context: StepContext) -> PlacementInput:
        with context.store.connection() as connection:
            row = connection.execute(
                """
                SELECT u.folder_path, u.inbox, u.original_filename, u.created_at,
                       u.client_modified_at, u.target_document_id, u.document_id,
                       a.proposed_filename, c.captured_at, d.value_date AS document_date
                FROM uploads AS u
                JOIN contents AS c ON c.id = u.content_id
                LEFT JOIN analyses AS a ON a.id = u.id
                LEFT JOIN analysis_attributes AS d
                    ON d.analysis_id = u.id AND d.key = 'document_date'
                WHERE u.id = %s
                """,
                (context.upload.id,),
            ).fetchone()
        if row is None:
            raise ValueError("Registering a document requires a stored original")
        return PlacementInput(
            folder_path=row["folder_path"], inbox=row["inbox"],
            original_filename=row["original_filename"], uploaded_at=row["created_at"],
            client_modified_at=row["client_modified_at"],
            target_document_id=row["target_document_id"],
            registered_document_id=row["document_id"],
            proposed_filename=row["proposed_filename"], captured_at=row["captured_at"],
            document_date=row["document_date"],
        )

    def run(self, context: StepContext, input: PlacementInput) -> Placement:
        return self.decide(input)

    def lock(self, connection: Connection[Row]) -> None:
        changes.lock(connection)

    def save(self, connection: Connection[Row], context: StepContext, output: Placement) -> StepRun:
        run_id = context.upload.id
        content = require_content(connection, run_id)
        upload = connection.execute(
            """
            SELECT target_document_id, expected_revision, document_id FROM uploads
            WHERE id = %s FOR UPDATE
            """,
            (run_id,),
        ).fetchone()
        assert upload is not None
        if output.action == "update":
            document = self.update(connection, upload, content.id)
        elif upload["document_id"] is not None:
            # Registered by an earlier run of this step, or moved by the user.
            document = documents.get(connection, upload["document_id"], include_deleted=True)
        else:
            assert output.library is not None and output.filename is not None
            folder_id = (
                self.folder(connection, output.folder_path)
                if output.folder_path is not None else None
            )
            document = documents.create(
                connection, content.id, output.library, output.filename,
                inbox=output.inbox, taken_on=output.taken_on, folder_id=folder_id,
                into_date_folder=output.into_date_folder,
            )
        connection.execute(
            "UPDATE uploads SET document_id = %s, updated_at = now() WHERE id = %s",
            (document.id, run_id),
        )
        if (
            document.deleted_at is not None or document.library != self.library
            or document.content_id != content.id
        ):
            return self.skipped(SUPERSEDED)
        documents.attach_analysis(connection, document.id, run_id)
        self.registered(connection)
        return self.succeeded(
            document_id=str(document.id), library=document.library,
            filename=document.filename, location=placement.location(connection, document),
            kept=output.action != "create",
        )

    def registered(self, connection: Connection[Row]) -> None:
        """What follows a registration in this library."""

    def folder(self, connection: Connection[Row], path: str) -> UUID:
        """The folder the user named; deleted since the upload was accepted, it fails for good."""
        try:
            return folders.at_path(connection, self.library, path).id
        except folders.FolderNotFound:
            raise StepFailed("folder_not_found", f"The folder {path} no longer exists.") from None

    def update(self, connection: Connection[Row], upload: Row, content_id: UUID) -> documents.Document:
        document = documents.get(connection, upload["target_document_id"], include_deleted=True)
        if document.library != self.library:
            raise StepFailed("document_moved", "The document was moved to the other library.")
        try:
            return documents.replace_content(
                connection, upload["target_document_id"], content_id, upload["expected_revision"],
            )
        except documents.RevisionConflict as exc:
            raise StepFailed("revision_conflict", str(exc)) from None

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
        return {"filename": document.filename, "location": placement.location(connection, document)}
