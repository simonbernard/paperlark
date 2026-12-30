"""Documents as users see them: a name, a library, and memberships in folders.

A document of the documents library without an active membership lies in the
root. A photo is always in exactly one folder of the media library: one the
user chose, or the date folder ("YYYY/YYYY-MM") of the day it was taken. A
document is *open* while nobody decided where it belongs, i.e. in the root.
Every function that changes data takes the library write lock first
(`changes.lock`).
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.errors import InvalidInput, UserError
from paperlark.library import changes, folders

Row = dict[str, Any]
Library = Literal["documents", "photos"]
MembershipKind = Literal["manual", "automatic", "rejected"]
INVALID_NAME = re.compile(r"[/\\\x00-\x1f\x7f]")
MAX_NAME = 255
ACTIVE = "m.kind <> 'rejected' AND NOT m.trashed"
PHOTO_PATH = re.compile(r"(\d{4})/(\d{4})-(\d{2})")


class DocumentNotFound(UserError, LookupError):
    code = "document_not_found"


class RevisionConflict(UserError):
    """The document changed since the client read the revision it expects."""

    code = "revision_conflict"


@dataclass(frozen=True)
class Document:
    id: UUID
    content_id: UUID
    filename: str
    library: Library
    revision: int
    inbox: bool
    taken_on: date | None
    analysis_id: UUID | None
    deleted_at: datetime | None
    created_at: datetime


COLUMNS = (
    "id, content_id, filename, library, revision, inbox, taken_on, analysis_id, "
    "deleted_at, created_at"
)


def valid_name(name: str) -> bool:
    return (
        1 <= len(name.strip()) <= MAX_NAME and INVALID_NAME.search(name) is None
        and name not in {".", ".."}
    )


def unique_name(filename: str, taken: set[str]) -> str:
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


def photo_path(day: date) -> str:
    """The date folder of a day in the media library, e.g. "2024/2024-06"."""
    return f"{day:%Y}/{day:%Y-%m}"


def day_in(path: str, current: date) -> date:
    """The day of a photo in the folder at `path`.

    In a date folder it is the same day of that month, clamped to the month's
    end; any other folder keeps the day.
    """
    match = PHOTO_PATH.fullmatch(path)
    if match is None or match[1] != match[2] or not 1 <= int(match[3]) <= 12:
        return current
    year, month = int(match[2]), int(match[3])
    return date(year, month, min(current.day, calendar.monthrange(year, month)[1]))


def date_folder(connection: Connection[Row], day: date) -> UUID:
    """The date folder of a day, created if missing."""
    return folders.ensure_path(connection, photo_path(day), "photos").id


def get(
    connection: Connection[Row], document_id: UUID, include_deleted: bool = False,
) -> Document:
    row = connection.execute(
        f"SELECT {COLUMNS} FROM documents WHERE id = %s", (document_id,)
    ).fetchone()
    if row is None or (row["deleted_at"] is not None and not include_deleted):
        raise DocumentNotFound("Document not found")
    return Document(**row)


def names_in_folder(connection: Connection[Row], folder_id: UUID, exclude: UUID) -> set[str]:
    rows = connection.execute(
        f"""
        SELECT lower(m.filename) AS name FROM memberships AS m
        WHERE m.folder_id = %s AND m.document_id <> %s AND {ACTIVE}
        """,
        (folder_id, exclude),
    ).fetchall()
    return {row["name"] for row in rows}


def in_root_condition(alias: str = "d", library: Library = "documents") -> str:
    """In the library's root: in no folder, not in the inbox, not deleted."""
    assert library in ("documents", "photos")
    return f"""
        {alias}.library = '{library}' AND {alias}.deleted_at IS NULL AND NOT {alias}.inbox
        AND NOT EXISTS (
            SELECT 1 FROM memberships AS m WHERE m.document_id = {alias}.id AND {ACTIVE}
        )
    """


def matchable_condition(alias: str = "d") -> str:
    """Documents the folder match considers: analyzed, in the documents library, not deleted."""
    return (
        f"{alias}.library = 'documents' AND {alias}.deleted_at IS NULL "
        f"AND {alias}.analysis_id IS NOT NULL"
    )


def open_condition(alias: str = "d") -> str:
    """Nobody decided yet where the document belongs; only open documents get suggestions."""
    return in_root_condition(alias)


def names_in_root(connection: Connection[Row], exclude: UUID, library: Library = "documents") -> set[str]:
    rows = connection.execute(
        f"SELECT lower(d.filename) AS name FROM documents AS d WHERE {in_root_condition('d', library)} AND d.id <> %s",
        (exclude,),
    ).fetchall()
    return {row["name"] for row in rows}


def set_filename(connection: Connection[Row], document_id: UUID, filename: str) -> None:
    connection.execute(
        "UPDATE documents SET filename = %s, updated_at = now() WHERE id = %s",
        (filename, document_id),
    )
    changes.record(connection, "document.renamed", document_id=document_id)


def active_folder_ids(connection: Connection[Row], document_id: UUID) -> list[UUID]:
    rows = connection.execute(
        f"SELECT m.folder_id FROM memberships AS m WHERE m.document_id = %s AND {ACTIVE}",
        (document_id,),
    ).fetchall()
    return [row["folder_id"] for row in rows]


def settle(connection: Connection[Row], document_id: UUID) -> None:
    """Give a document that ends up in the root a free name there."""
    document = get(connection, document_id)
    if document.inbox or active_folder_ids(connection, document_id):
        return
    filename = unique_name(document.filename, names_in_root(connection, document_id, document.library))
    if filename != document.filename:
        set_filename(connection, document_id, filename)


def create(
    connection: Connection[Row], content_id: UUID, library: Library, filename: str, *,
    inbox: bool = False, taken_on: date | None = None, folder_id: UUID | None = None,
    into_date_folder: bool = False,
) -> Document:
    """Create a document; with `folder_id` it starts there as the user's choice.

    A photo without a folder starts in the root, or with `into_date_folder` (it came
    through the inbox) in the date folder of the day it was taken.
    """
    changes.lock(connection)
    if not valid_name(filename):
        raise InvalidInput("Invalid file name", "invalid_file_name")
    document_id = uuid4()
    connection.execute(
        """
        INSERT INTO documents (id, content_id, filename, library, inbox, taken_on)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (document_id, content_id, filename, library, inbox, taken_on),
    )
    changes.record(connection, "document.created", document_id=document_id)
    if folder_id is None and library == "photos" and into_date_folder:
        assert taken_on is not None
        folder_id = date_folder(connection, taken_on)
    if folder_id is not None:
        add_membership(connection, document_id, folder_id, "manual")
    settle(connection, document_id)
    return get(connection, document_id)


def add_membership(
    connection: Connection[Row], document_id: UUID, folder_id: UUID, kind: MembershipKind,
    reason: str | None = None,
) -> bool:
    """Put a document into a folder; automatic never overrides a user's choice.

    A photo is in exactly one folder: putting it into another moves it there.
    """
    changes.lock(connection)
    document = get(connection, document_id)
    folder = connection.execute("SELECT library FROM folders WHERE id = %s", (folder_id,)).fetchone()
    if folder is None or folder["library"] != document.library:
        raise InvalidInput("The folder belongs to the other library", "folder_in_other_library")
    if document.library == "photos":
        if kind != "manual":
            raise ValueError("Only the user puts photos into folders")
        leave_folders(connection, document_id, except_folder=folder_id)
    existing = connection.execute(
        "SELECT kind FROM memberships WHERE document_id = %s AND folder_id = %s",
        (document_id, folder_id),
    ).fetchone()
    if existing is not None and (existing["kind"] == kind or (
        kind == "automatic" and existing["kind"] in {"manual", "rejected"}
    )):
        return False
    filename = unique_name(document.filename, names_in_folder(connection, folder_id, document_id))
    connection.execute(
        """
        INSERT INTO memberships (document_id, folder_id, kind, filename, reason)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (document_id, folder_id) DO UPDATE SET
            kind = EXCLUDED.kind, filename = EXCLUDED.filename, reason = EXCLUDED.reason,
            trashed = false, updated_at = now()
        """,
        (document_id, folder_id, kind, filename, reason),
    )
    changes.record(connection, "membership.added", document_id=document_id, folder_id=folder_id)
    if document.inbox:
        connection.execute("UPDATE documents SET inbox = false WHERE id = %s", (document_id,))
    return True


def remove_automatic(connection: Connection[Row], document_id: UUID, folder_id: UUID) -> bool:
    changes.lock(connection)
    removed = connection.execute(
        """
        DELETE FROM memberships
        WHERE document_id = %s AND folder_id = %s AND kind = 'automatic'
        RETURNING folder_id
        """,
        (document_id, folder_id),
    ).fetchone()
    if removed is None:
        return False
    changes.record(connection, "membership.removed", document_id=document_id, folder_id=folder_id)
    return True


def leave_folders(
    connection: Connection[Row], document_id: UUID, except_folder: UUID | None = None,
) -> None:
    """Take the document out of all its folders (but one), forgetting rejections too."""
    removed = connection.execute(
        """
        DELETE FROM memberships WHERE document_id = %s AND folder_id IS DISTINCT FROM %s
        RETURNING folder_id
        """,
        (document_id, except_folder),
    ).fetchall()
    for row in removed:
        changes.record(connection, "membership.removed", document_id=document_id, folder_id=row["folder_id"])


def reject(
    connection: Connection[Row], document_id: UUID, folder_id: UUID, keep: bool = False,
) -> None:
    """The user removed the document from a folder; it is never put back automatically.

    Removing it from its last folder deletes it, unless `keep` leaves it in the
    root. A deleted document keeps that membership, so restoring puts it back.
    Photos too: taken out of their folder with `keep`, they lie in the root. They are
    never filed automatically, so nothing needs to remember the user's choice.
    """
    changes.lock(connection)
    document = get(connection, document_id)
    if document.library == "photos" and folder_id in active_folder_ids(connection, document_id):
        if keep:
            leave_folders(connection, document_id)
            settle(connection, document_id)
        else:
            soft_delete(connection, document_id)
        return
    others = [item for item in active_folder_ids(connection, document_id) if item != folder_id]
    if not others and not keep and folder_id in active_folder_ids(connection, document_id):
        soft_delete(connection, document_id)
        return
    updated = connection.execute(
        """
        UPDATE memberships SET kind = 'rejected', updated_at = now()
        WHERE document_id = %s AND folder_id = %s AND kind <> 'rejected'
        RETURNING folder_id
        """,
        (document_id, folder_id),
    ).fetchone()
    if updated is None:
        connection.execute(
            """
            INSERT INTO memberships (document_id, folder_id, kind, filename)
            VALUES (%s, %s, 'rejected', %s) ON CONFLICT DO NOTHING
            """,
            (document_id, folder_id, document.filename),
        )
        return
    changes.record(connection, "membership.removed", document_id=document_id, folder_id=folder_id)
    settle(connection, document_id)


def rename(connection: Connection[Row], document_id: UUID, filename: str) -> Document:
    """One name in all folders; a taken name gets " (2)" only where it is taken."""
    changes.lock(connection)
    filename = " ".join(filename.split())
    if not valid_name(filename):
        raise InvalidInput("Invalid file name", "invalid_file_name")
    document = get(connection, document_id)
    if filename == document.filename:
        return document
    connection.execute(
        "UPDATE documents SET filename = %s, updated_at = now() WHERE id = %s",
        (filename, document_id),
    )
    for folder_id in active_folder_ids(connection, document_id):
        connection.execute(
            "UPDATE memberships SET filename = %s, updated_at = now() WHERE document_id = %s AND folder_id = %s",
            (unique_name(filename, names_in_folder(connection, folder_id, document_id)),
             document_id, folder_id),
        )
    changes.record(connection, "document.renamed", document_id=document_id)
    settle(connection, document_id)
    return get(connection, document_id)


def redate(connection: Connection[Row], document_id: UUID, folder_id: UUID) -> None:
    """A photo moved into another month's date folder was taken in that month."""
    document = get(connection, document_id)
    assert document.taken_on is not None
    day = day_in(folders.path_of(connection, folder_id), document.taken_on)
    if day != document.taken_on:
        connection.execute(
            "UPDATE documents SET taken_on = %s, updated_at = now() WHERE id = %s", (day, document_id),
        )
        changes.record(connection, "document.dated", document_id=document_id)


def soft_delete(connection: Connection[Row], document_id: UUID) -> None:
    changes.lock(connection)
    get(connection, document_id)
    connection.execute(
        "UPDATE documents SET deleted_at = now(), updated_at = now() WHERE id = %s", (document_id,),
    )
    connection.execute(
        "UPDATE memberships SET trashed = true WHERE document_id = %s", (document_id,),
    )
    changes.record(connection, "document.deleted", document_id=document_id)


def restore(connection: Connection[Row], document_id: UUID) -> Document:
    """Undo a deletion; names that were taken meanwhile get " (2)"."""
    changes.lock(connection)
    document = get(connection, document_id, include_deleted=True)
    if document.deleted_at is None:
        return document
    connection.execute(
        "UPDATE documents SET deleted_at = NULL, updated_at = now() WHERE id = %s", (document_id,),
    )
    rows = connection.execute(
        "SELECT folder_id, kind, filename FROM memberships WHERE document_id = %s AND trashed",
        (document_id,),
    ).fetchall()
    for row in rows:
        filename = row["filename"]
        if row["kind"] != "rejected":
            filename = unique_name(filename, names_in_folder(connection, row["folder_id"], document_id))
        connection.execute(
            """
            UPDATE memberships SET trashed = false, filename = %s, updated_at = now()
            WHERE document_id = %s AND folder_id = %s
            """,
            (filename, document_id, row["folder_id"]),
        )
    changes.record(connection, "document.restored", document_id=document_id)
    if document.library == "photos" and not active_folder_ids(connection, document_id):
        # Its folder was deleted meanwhile.
        assert document.taken_on is not None
        add_membership(connection, document_id, date_folder(connection, document.taken_on), "manual")
    settle(connection, document_id)
    return get(connection, document_id)


def check_revision(connection: Connection[Row], document_id: UUID, expected_revision: int) -> None:
    """Whether new content for the document may still be accepted at this revision.

    A document in the trash accepts it too: a new version restores it.
    """
    if get(connection, document_id, include_deleted=True).revision != expected_revision:
        raise RevisionConflict("The document changed since this upload was prepared.")


def replace_content(
    connection: Connection[Row], document_id: UUID, content_id: UUID, expected_revision: int,
) -> Document:
    """Point a known document at new content if nobody changed it since the upload began.

    An edit wins over a deletion: a document in the trash is restored first.
    Equal content means this or a previous run already applied the update.
    """
    changes.lock(connection)
    document = get(connection, document_id, include_deleted=True)
    if document.content_id != content_id and document.revision != expected_revision:
        raise RevisionConflict("The document changed since this upload was prepared.")
    if document.deleted_at is not None:
        restore(connection, document_id)
    if document.content_id != content_id:
        connection.execute(
            """
            UPDATE documents SET revision = revision + 1, content_id = %s, updated_at = now(),
                matched_definitions = NULL, matched_knowledge = NULL
            WHERE id = %s
            """,
            (content_id, document_id),
        )
        changes.record(connection, "document.content", document_id=document_id)
    return get(connection, document_id)


def put_in_folder(connection: Connection[Row], document_id: UUID, folder_id: UUID) -> None:
    """The user's choice of a folder of the document's library.

    A photo moved into another month's date folder gets that month as its date.
    """
    changes.lock(connection)
    if folders.get(connection, folder_id).library != get(connection, document_id).library:
        raise InvalidInput("The folder belongs to the other library", "folder_in_other_library")
    if get(connection, document_id).library == "photos":
        redate(connection, document_id, folder_id)
    add_membership(connection, document_id, folder_id, "manual")
    settle(connection, document_id)


def change_library(
    connection: Connection[Row], document_id: UUID, library: Library, folder_id: UUID | None = None,
) -> Document:
    """The user moves a document to the other library; only the user ever does.

    It keeps its name and goes into `folder_id`, or else into the root or its
    date folder. Its folders, suggestions, and analysis belong to the old
    library and are dropped; the new library's pipeline analyzes it anew.
    """
    changes.lock(connection)
    document = get(connection, document_id)
    if document.library == library:
        raise InvalidInput("The document is already in this library", "already_in_library")
    if folder_id is not None and folders.get(connection, folder_id).library != library:
        raise InvalidInput("The folder belongs to the other library", "folder_in_other_library")
    leave_folders(connection, document_id)
    connection.execute("DELETE FROM suggestions WHERE document_id = %s", (document_id,))
    taken_on = None
    if library == "photos":
        row = connection.execute(
            "SELECT captured_at FROM contents WHERE id = %s", (document.content_id,),
        ).fetchone()
        taken_on = (row["captured_at"] if row and row["captured_at"] else document.created_at).date()
    connection.execute(
        """
        UPDATE documents SET library = %s, taken_on = %s, inbox = false, analysis_id = NULL,
            matched_definitions = NULL, matched_knowledge = NULL, updated_at = now()
        WHERE id = %s
        """,
        (library, taken_on, document_id),
    )
    if document.analysis_id is not None:
        connection.execute("DELETE FROM analyses WHERE id = %s", (document.analysis_id,))
    changes.record(connection, "document.moved", document_id=document_id)
    if library == "photos":
        assert taken_on is not None
        target = folder_id or date_folder(connection, taken_on)
        redate(connection, document_id, target)
        add_membership(connection, document_id, target, "manual")
    elif folder_id is not None:
        add_membership(connection, document_id, folder_id, "manual")
    settle(connection, document_id)
    return get(connection, document_id)


def attach_analysis(connection: Connection[Row], document_id: UUID, analysis_id: UUID) -> None:
    """Make a run's analysis the document's current one; the previous one is dropped."""
    previous = get(connection, document_id, include_deleted=True).analysis_id
    if previous == analysis_id:
        return
    connection.execute(
        """
        UPDATE documents SET analysis_id = %s, matched_definitions = NULL,
            matched_knowledge = NULL, updated_at = now()
        WHERE id = %s
        """,
        (analysis_id, document_id),
    )
    if previous is not None:
        connection.execute("DELETE FROM analyses WHERE id = %s", (previous,))


def stamp_match(
    connection: Connection[Row], document_id: UUID, definitions: str, knowledge: str,
) -> None:
    """Remember which folder state the stored match saw."""
    connection.execute(
        "UPDATE documents SET matched_definitions = %s, matched_knowledge = %s WHERE id = %s",
        (definitions, knowledge, document_id),
    )


def leave_inbox(connection: Connection[Row], document_id: UUID) -> None:
    """Filing an inbox document without a matching folder puts it into the root."""
    changes.lock(connection)
    updated = connection.execute(
        "UPDATE documents SET inbox = false WHERE id = %s AND inbox RETURNING id", (document_id,),
    ).fetchone()
    if updated is not None:
        changes.record(connection, "document.filed", document_id=document_id)
        settle(connection, document_id)


# Reading ---------------------------------------------------------------------

LIST_COLUMNS = """
    d.id, d.filename, d.library, d.revision, d.inbox, d.taken_on, d.deleted_at,
    d.created_at, d.updated_at, c.sha256, c.size_bytes, c.mime_type, c.preview_path
"""


@dataclass(frozen=True)
class Order:
    """A listing's sort as SQL expressions with their types; the last one makes it unique.

    Pages continue after a position: the sort values of the last row seen, as text. Every
    listing selects them as `position`, which the API turns into its cursor.
    """

    columns: tuple[tuple[str, str], ...]
    descending: bool = False

    def by(self) -> str:
        direction = "DESC" if self.descending else "ASC"
        return ", ".join(f"{expression} {direction}" for expression, _ in self.columns)

    def position(self) -> str:
        return "ARRAY[" + ", ".join(f"({expression})::text" for expression, _ in self.columns) + "] AS position"

    def after(self, position: list[str] | None) -> tuple[str, tuple[Any, ...]]:
        """A condition for the rows after `position`, and its parameters."""
        if position is None:
            return "true", ()
        if len(position) != len(self.columns):
            raise InvalidInput("Invalid cursor", "invalid_cursor")
        try:
            values = tuple(PARSE[kind](value) for (_, kind), value in zip(self.columns, position))
        except (TypeError, ValueError):
            raise InvalidInput("Invalid cursor", "invalid_cursor") from None
        expressions = ", ".join(expression for expression, _ in self.columns)
        placeholders = ", ".join(f"%s::{kind}" for _, kind in self.columns)
        return f"({expressions}) {'<' if self.descending else '>'} ({placeholders})", values


# A cursor comes from the client, so its values are checked before they reach SQL.
PARSE = {"timestamptz": datetime.fromisoformat, "date": date.fromisoformat, "uuid": UUID, "text": str}

NEWEST = Order((("d.created_at", "timestamptz"), ("d.id", "uuid")), descending=True)
BY_NAME = Order((("lower(m.filename)", "text"), ("d.id", "uuid")))
TRASHED = Order((("d.deleted_at", "timestamptz"), ("d.id", "uuid")), descending=True)
TAKEN = Order((("d.taken_on", "date"), ("d.created_at", "timestamptz"), ("d.id", "uuid")), descending=True)


def page(
    connection: Connection[Row], source: str, condition: str, params: tuple[Any, ...], order: Order,
    after: list[str] | None, limit: int, columns: str = "d.filename AS name",
) -> list[Row]:
    """Up to `limit` + 1 rows after `after`; the extra row tells that another page follows."""
    position, position_params = order.after(after)
    return connection.execute(
        f"""
        SELECT {LIST_COLUMNS}, {columns}, {order.position()}
        FROM {source}
        WHERE {condition} AND {position}
        ORDER BY {order.by()}
        LIMIT %s
        """,
        (*params, *position_params, limit + 1),
    ).fetchall()


DOCUMENTS = "documents AS d JOIN contents AS c ON c.id = d.content_id"


def list_folder(connection: Connection[Row], folder_id: UUID, after: list[str] | None, limit: int) -> list[Row]:
    return page(
        connection,
        "memberships AS m JOIN documents AS d ON d.id = m.document_id JOIN contents AS c ON c.id = d.content_id",
        f"m.folder_id = %s AND {ACTIVE} AND d.deleted_at IS NULL", (folder_id,), BY_NAME, after, limit,
        "m.filename AS name, m.kind AS membership, m.reason",
    )


def list_open(connection: Connection[Row], after: list[str] | None, limit: int) -> list[Row]:
    return page(connection, DOCUMENTS, open_condition(), (), NEWEST, after, limit)


def in_library(library: Library | None) -> tuple[str, tuple[Any, ...]]:
    """A condition limiting a listing to one library; None keeps both."""
    return ("true", ()) if library is None else ("d.library = %s", (library,))


def list_inbox(
    connection: Connection[Row], library: Library | None, after: list[str] | None, limit: int,
) -> list[Row]:
    condition, params = in_library(library)
    return page(connection, DOCUMENTS, f"d.inbox AND d.deleted_at IS NULL AND {condition}", params, NEWEST, after, limit)


def list_trash(
    connection: Connection[Row], library: Library | None, after: list[str] | None, limit: int,
) -> list[Row]:
    condition, params = in_library(library)
    return page(connection, DOCUMENTS, f"d.deleted_at IS NOT NULL AND {condition}", params, TRASHED, after, limit)


def detail(connection: Connection[Row], document_id: UUID) -> Row:
    document = get(connection, document_id, include_deleted=True)
    content = connection.execute(
        """
        SELECT c.sha256, c.size_bytes, c.format, c.mime_type, c.preview_path,
               c.captured_at, a.value AS partner_name
        FROM contents AS c
        LEFT JOIN analysis_attributes AS a ON a.analysis_id = %s AND a.key = 'partner'
        WHERE c.id = %s
        """,
        (document.analysis_id, document.content_id),
    ).fetchone()
    # What the current analysis read from the document; the most telling facts first.
    facts = connection.execute(
        """
        SELECT a.key, a.value, k.value_type, k.labels FROM analysis_attributes AS a
        JOIN attribute_keys AS k ON k.key = a.key
        WHERE a.analysis_id = %s
        ORDER BY array_position(ARRAY['document_type', 'document_date', 'partner'], a.key),
                 k.labels->>'en'
        """,
        (document.analysis_id,),
    ).fetchall() if document.analysis_id else []
    tags = [
        row["tag"] for row in connection.execute(
            "SELECT tag FROM analysis_tags WHERE analysis_id = %s ORDER BY lower(tag)",
            (document.analysis_id,),
        ).fetchall()
    ] if document.analysis_id else []
    paths = {folder.id: folder.path for folder in folders.all_folders(connection)}
    memberships = connection.execute(
        """
        SELECT folder_id, kind, filename, reason, trashed, updated_at FROM memberships
        WHERE document_id = %s
        """,
        (document_id,),
    ).fetchall()
    return {
        "id": document.id, "filename": document.filename, "library": document.library,
        "revision": document.revision, "inbox": document.inbox, "taken_on": document.taken_on,
        # False while the pipeline of the library it was moved to analyzes it.
        "analyzed": document.analysis_id is not None,
        "deleted_at": document.deleted_at, "created_at": document.created_at,
        "content": content,
        "facts": facts,
        "tags": tags,
        "memberships": sorted(
            ({**row, "path": paths.get(row["folder_id"])} for row in memberships),
            key=lambda row: (row["path"] or "").lower(),
        ),
    }


def pages(connection: Connection[Row], document_id: UUID) -> list[Row]:
    """The text and, for images, the description of each page of the current analysis."""
    document = get(connection, document_id, include_deleted=True)
    if document.analysis_id is None:
        return []
    return connection.execute(
        """
        SELECT page, text, description, source FROM analysis_pages
        WHERE analysis_id = %s ORDER BY page
        """,
        (document.analysis_id,),
    ).fetchall()


def media(
    connection: Connection[Row], after: list[str] | None, limit: int, folder_id: UUID | None = None,
) -> list[Row]:
    """Photos, newest first; with a folder, only those in it and its subfolders."""
    within, params = "true", ()
    if folder_id is not None:
        within = f"""EXISTS (
            SELECT 1 FROM memberships AS m
            WHERE m.document_id = d.id AND m.folder_id = ANY(%s) AND {ACTIVE}
        )"""
        params = (folders.subtree(connection, folder_id),)
    return page(
        connection, DOCUMENTS, f"d.library = 'photos' AND d.deleted_at IS NULL AND {within}", params,
        TAKEN, after, limit,
    )


def media_months(connection: Connection[Row]) -> list[Row]:
    return connection.execute(
        """
        SELECT to_char(taken_on, 'YYYY-MM') AS month, count(*) AS count FROM documents
        WHERE library = 'photos' AND deleted_at IS NULL
        GROUP BY 1 ORDER BY 1 DESC
        """
    ).fetchall()
