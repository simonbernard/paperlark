"""Documents, step 6: register the run as a document in its folder, the root, or the inbox."""

from __future__ import annotations

from psycopg import Connection

from paperlark.jobs import library_match
from paperlark.library import placement
from paperlark.pipeline.steps.register import RegisterStep
from paperlark.pipeline.store import Row


class RegisterDocument(RegisterStep):
    name = "register_document"
    library = "documents"
    decide = staticmethod(placement.decide_document)

    def registered(self, connection: Connection[Row]) -> None:
        library_match.request(connection)
