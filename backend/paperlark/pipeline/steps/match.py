"""Step 8: match the document with the user's folders; inbox documents without one go to the root."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from psycopg import Connection

from paperlark.library import changes, documents, matching
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import StepRun


@dataclass(frozen=True)
class Matched:
    input: matching.MatchInput | None
    choice: matching.Choice | None


class MatchSummary(Summary):
    folders: list[str]
    suggested: list[str]
    new_folder: str | None = None
    added: int
    removed: int
    outdated: bool
    matcher_version: int


class MatchFolders(Step[matching.MatchInput | None, Matched]):
    name = "match_folders"
    requires = ("register_document",)
    failure = ("folder_matching_failed", "Could not match the document with folders")
    detailed_errors = True
    summary = MatchSummary

    def load(self, context: StepContext) -> matching.MatchInput | None:
        with context.store.connection() as connection:
            row = connection.execute(
                f"""
                SELECT d.id, ({documents.matchable_condition()}) AS matchable
                FROM uploads AS u JOIN documents AS d ON d.id = u.document_id WHERE u.id = %s
                """,
                (context.upload.id,),
            ).fetchone()
            if row is None:
                raise ValueError("Run register_document before matching folders")
            if not row["matchable"]:
                return None
            return matching.load_input(connection, row["id"])

    def run(self, context: StepContext, input: matching.MatchInput | None) -> Matched:
        if input is None:
            return Matched(None, None)
        return Matched(input, matching.ask(context.models, context.settings, input))

    def lock(self, connection: Connection[Row]) -> None:
        changes.lock(connection)

    def save(self, connection: Connection[Row], context: StepContext, output: Matched) -> StepRun:
        if output.input is None:
            return StepRun(
                self.name, "skipped",
                message="Photos, kept media items, and deleted documents are not matched.",
            )
        # An outdated answer is not an error: the library job matches the document again.
        return self.succeeded(**matching.apply(connection, output.input, output.choice))

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, object]:
        return {}
