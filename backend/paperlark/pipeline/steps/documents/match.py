"""Documents, step 7: match the document with the user's folders; an inbox document goes into
the folder that fits, or the root."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from paperlark.jobs import library_match
from paperlark.library import changes, documents, matching
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import StepRun


@dataclass(frozen=True)
class Matched:
    input: matching.MatchInput | None
    choice: matching.Choice | None


class MatchSummary(Summary):
    # Where the document is afterwards; none for the root or the inbox.
    folder: str | None = None
    suggested: list[str]
    new_folder: str | None = None
    # Whether this match put an inbox document into its folder.
    placed: bool
    outdated: bool


class MatchFolders(Step[matching.MatchInput | None, Matched]):
    name = "match_folders"
    failure = ("folder_matching_failed", "Could not match the document with folders")
    detailed_errors = True
    summary = MatchSummary

    def load(self, context: StepContext) -> matching.MatchInput | None:
        with context.store.connection() as connection:
            row = connection.execute(
                f"""
                SELECT d.id, ({documents.matchable_condition()}) AND d.analysis_id = u.id AS matchable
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
            return self.skipped("The document changed meanwhile or is deleted; it is not matched.")
        result = matching.apply(connection, output.input, output.choice)
        if result["outdated"]:
            # Not an error: the document stays stale and the library job matches it again.
            library_match.request(connection, delay_seconds=0)
        return self.succeeded(**result)
