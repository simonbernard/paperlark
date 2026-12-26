"""Documents as users see them: a name, a library, and memberships in folders.

A document of the documents library without an active membership lies in the
root; photos lie in the media library by day. A document is *open* while nobody
decided where it belongs: in the root, or an image of a document in the media
library whose library the user has not confirmed. Every function that changes
data takes the library write lock first (`changes.lock`).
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

from paperlark.library import changes
from paperlark.pipeline.types import Library, StepFailed

Row = dict[str, Any]
MembershipKind = Literal["manual", "automatic", "rejected"]
INVALID_NAME = re.compile(r"[/\\\x00-\x1f\x7f]")
MAX_NAME = 255
ACTIVE = "m.kind <> 'rejected' AND NOT m.trashed"
PHOTO_PATH = re.compile(r"(\d{4})/(\d{4})-(\d{2})")


class DocumentNotFound(LookupError):
    pass


@dataclass(frozen=True)
class Document:
    id: UUID
    content_id: UUID
    filename: str
    library: Library
    revision: int
    inbox: bool
    taken_on: date | None
    library_confirmed: bool
    deleted_at: datetime | None
    created_at: datetime


COLUMNS = (
    "id, content_id, filename, library, revision, inbox, taken_on, library_confirmed, "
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
    """The media library folder of a day, e.g. "2024/2024-06"; derived, never stored."""
    return f"{day:%Y}/{day:%Y-%m}"


def day_in(path: str, current: date) -> date:
    """The day a photo moved into `path` gets: same day of month, clamped to the month."""
    match = PHOTO_PATH.fullmatch(path)
    if match is None or match[1] != match[2] or not 1 <= int(match[3]) <= 12:
        raise ValueError("Photo folders are YYYY/YYYY-MM")
    year, month = int(match[2]), int(match[3])
    return date(year, month, min(current.day, calendar.monthrange(year, month)[1]))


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


def in_root_condition(alias: str = "d") -> str:
    return f"""
        {alias}.library = 'documents' AND {alias}.deleted_at IS NULL AND NOT {alias}.inbox
        AND NOT EXISTS (
            SELECT 1 FROM memberships AS m WHERE m.document_id = {alias}.id AND {ACTIVE}
        )
    """


def document_image_condition(alias: str = "d") -> str:
    """A media library item the vision model sees as a document, unless the user kept it."""
    return f"""
        {alias}.library = 'photos' AND NOT {alias}.library_confirmed AND EXISTS (
            SELECT 1 FROM contents AS dc WHERE dc.id = {alias}.content_id AND dc.kind = 'document'
        )
    """


def matchable_condition(alias: str = "d") -> str:
    """Documents the folder match considers; photos only if they show a document."""
    return f"""
        {alias}.deleted_at IS NULL
        AND ({alias}.library = 'documents' OR ({document_image_condition(alias)}))
    """


def open_condition(alias: str = "d") -> str:
    """Nobody decided yet where the document belongs; only open documents get suggestions."""
    return f"(({in_root_condition(alias)}) OR ({alias}.deleted_at IS NULL AND {document_image_condition(alias)}))"


def names_in_root(connection: Connection[Row], exclude: UUID) -> set[str]:
    rows = connection.execute(
        f"SELECT lower(d.filename) AS name FROM documents AS d WHERE {in_root_condition()} AND d.id <> %s",
        (exclude,),
    ).fetchall()
    return {row["name"] for row in rows}


def names_in_month(connection: Connection[Row], day: date, exclude: UUID) -> set[str]:
    rows = connection.execute(
        """
        SELECT lower(filename) AS name FROM documents
        WHERE library = 'photos' AND deleted_at IS NULL AND id <> %s
            AND date_trunc('month', taken_on) = date_trunc('month', %s::date)
        """,
        (exclude, day),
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
    """Give a document that ends up in the root or a photo month a free name there."""
    document = get(connection, document_id)
    if document.library == "photos":
        assert document.taken_on is not None
        taken = names_in_month(connection, document.taken_on, document_id)
    elif document.inbox or active_folder_ids(connection, document_id):
        return
    else:
        taken = names_in_root(connection, document_id)
    filename = unique_name(document.filename, taken)
    if filename != document.filename:
        set_filename(connection, document_id, filename)


def create(
    connection: Connection[Row], content_id: UUID, library: Library, filename: str, *,
    inbox: bool = False, taken_on: date | None = None, folder_id: UUID | None = None,
) -> Document:
    """Create a document; with `folder_id` it starts there as the user's choice."""
    changes.lock(connection)
    if not valid_name(filename):
        raise ValueError("Invalid file name")
    document_id = uuid4()
    connection.execute(
        """
        INSERT INTO documents (id, content_id, filename, library, inbox, taken_on)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (document_id, content_id, filename, library, inbox, taken_on),
    )
    changes.record(connection, "document.created", document_id=document_id)
    if folder_id is not None:
        add_membership(connection, document_id, folder_id, "manual")
    settle(connection, document_id)
    return get(connection, document_id)


def add_membership(
    connection: Connection[Row], document_id: UUID, folder_id: UUID, kind: MembershipKind,
    reason: str | None = None,
) -> bool:
    """Put a document into a folder; automatic never overrides a user's choice."""
    changes.lock(connection)
    document = get(connection, document_id)
    if document.library != "documents":
        raise ValueError("Only documents can be in folders")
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


def reject(
    connection: Connection[Row], document_id: UUID, folder_id: UUID, keep: bool = False,
) -> None:
    """The user removed the document from a folder; it is never put back automatically.

    Removing it from its last folder deletes it, unless `keep` leaves it in the
    root. A deleted document keeps that membership, so restoring puts it back.
    """
    changes.lock(connection)
    document = get(connection, document_id)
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
        raise ValueError("Invalid file name")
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


def move_photo(connection: Connection[Row], document_id: UUID, path: str) -> Document:
    """A photo moved to another month folder corrects its date taken."""
    changes.lock(connection)
    document = get(connection, document_id)
    if document.library != "photos":
        raise ValueError("Only photos have a date folder")
    assert document.taken_on is not None
    day = day_in(path, document.taken_on)
    if photo_path(day) == photo_path(document.taken_on):
        return document
    connection.execute(
        "UPDATE documents SET taken_on = %s, updated_at = now() WHERE id = %s", (day, document_id),
    )
    changes.record(connection, "document.dated", document_id=document_id)
    settle(connection, document_id)
    return get(connection, document_id)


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
    settle(connection, document_id)
    return get(connection, document_id)


def replace_content(
    connection: Connection[Row], document_id: UUID, content_id: UUID, expected_revision: int,
) -> Document:
    """Point a known document at new content if nobody changed it since the upload began."""
    changes.lock(connection)
    updated = connection.execute(
        """
        UPDATE documents SET revision = revision + 1, content_id = %s, updated_at = now(),
            matched_definitions = NULL, matched_knowledge = NULL
        WHERE id = %s AND revision = %s AND content_id <> %s AND deleted_at IS NULL
        RETURNING id
        """,
        (content_id, document_id, expected_revision, content_id),
    ).fetchone()
    document = get(connection, document_id, include_deleted=True)
    if document.deleted_at is not None:
        raise StepFailed("document_deleted", "The document was deleted; restore it to update it.")
    if updated is not None:
        changes.record(connection, "document.content", document_id=document_id)
    elif document.content_id != content_id:
        # Equal content means this or a previous run already applied the update.
        raise StepFailed("revision_conflict", "The document changed since this upload was prepared.")
    return document


def put_in_folder(connection: Connection[Row], document_id: UUID, folder_id: UUID) -> None:
    """The user's choice of a folder; an item of the media library moves to the documents."""
    changes.lock(connection)
    if get(connection, document_id).library == "photos":
        move_to_documents(connection, document_id)
    add_membership(connection, document_id, folder_id, "manual")
    settle(connection, document_id)


def move_to_documents(connection: Connection[Row], document_id: UUID) -> Document:
    """The user takes an image out of the media library; it gets the proposed name.

    The caller files it and then settles its name where it ends up.
    """
    changes.lock(connection)
    document = get(connection, document_id)
    if document.library == "documents":
        return document
    proposed = connection.execute(
        "SELECT proposed_filename FROM contents WHERE id = %s", (document.content_id,),
    ).fetchone()
    filename = proposed["proposed_filename"] if proposed and proposed["proposed_filename"] else None
    # As a document it is matched anew: it may now also be filed automatically.
    connection.execute(
        """
        UPDATE documents SET library = 'documents', taken_on = NULL, library_confirmed = true,
            filename = %s, matched_definitions = NULL, matched_knowledge = NULL, updated_at = now()
        WHERE id = %s
        """,
        (filename if filename and valid_name(filename) else document.filename, document_id),
    )
    changes.record(connection, "document.moved", document_id=document_id)
    return get(connection, document_id)


def confirm_library(connection: Connection[Row], document_id: UUID) -> Document:
    """The user keeps the document in its library; it is no longer open there."""
    changes.lock(connection)
    get(connection, document_id)
    connection.execute(
        "UPDATE documents SET library_confirmed = true, updated_at = now() WHERE id = %s",
        (document_id,),
    )
    return get(connection, document_id)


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


def list_folder(connection: Connection[Row], folder_id: UUID) -> list[Row]:
    return connection.execute(
        f"""
        SELECT {LIST_COLUMNS}, m.filename AS name, m.kind AS membership, m.reason
        FROM memberships AS m
        JOIN documents AS d ON d.id = m.document_id
        JOIN contents AS c ON c.id = d.content_id
        WHERE m.folder_id = %s AND {ACTIVE} AND d.deleted_at IS NULL
        ORDER BY lower(m.filename)
        """,
        (folder_id,),
    ).fetchall()


def list_where(connection: Connection[Row], condition: str, order: str = "lower(d.filename)") -> list[Row]:
    return connection.execute(
        f"""
        SELECT {LIST_COLUMNS}, d.filename AS name
        FROM documents AS d JOIN contents AS c ON c.id = d.content_id
        WHERE {condition} ORDER BY {order}
        """
    ).fetchall()


def list_open(connection: Connection[Row]) -> list[Row]:
    return list_where(connection, open_condition(), "d.created_at DESC, d.id")


def list_inbox(connection: Connection[Row]) -> list[Row]:
    return list_where(
        connection, "d.inbox AND d.deleted_at IS NULL", "d.created_at DESC",
    )


def list_trash(connection: Connection[Row]) -> list[Row]:
    return list_where(connection, "d.deleted_at IS NOT NULL", "d.deleted_at DESC")


def detail(connection: Connection[Row], document_id: UUID) -> Row:
    from paperlark.library.folders import all_folders

    document = get(connection, document_id, include_deleted=True)
    content = connection.execute(
        """
        SELECT c.sha256, c.size_bytes, c.format, c.mime_type, c.kind, c.preview_path,
               c.captured_at, p.name AS partner_name
        FROM contents AS c LEFT JOIN partners AS p ON p.id = c.partner_id
        WHERE c.id = %s
        """,
        (document.content_id,),
    ).fetchone()
    paths = {folder.id: folder.path for folder in all_folders(connection)}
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
        "library_confirmed": document.library_confirmed,
        "path": photo_path(document.taken_on) if document.taken_on is not None else None,
        "deleted_at": document.deleted_at, "created_at": document.created_at,
        "content": content,
        "memberships": sorted(
            ({**row, "path": paths.get(row["folder_id"])} for row in memberships),
            key=lambda row: (row["path"] or "").lower(),
        ),
    }


def media(
    connection: Connection[Row], after: tuple[date, datetime, UUID] | None, limit: int,
) -> list[Row]:
    """Photos, newest first; `after` is the (day, created, id) of the last photo seen."""
    condition = "true" if after is None else "(d.taken_on, d.created_at, d.id) < (%s, %s, %s)"
    return connection.execute(
        f"""
        SELECT {LIST_COLUMNS}, d.filename AS name
        FROM documents AS d JOIN contents AS c ON c.id = d.content_id
        WHERE d.library = 'photos' AND d.deleted_at IS NULL AND {condition}
        ORDER BY d.taken_on DESC, d.created_at DESC, d.id DESC
        LIMIT %s
        """,
        (*(after or ()), limit),
    ).fetchall()


def media_months(connection: Connection[Row]) -> list[Row]:
    return connection.execute(
        """
        SELECT to_char(taken_on, 'YYYY-MM') AS month, count(*) AS count FROM documents
        WHERE library = 'photos' AND deleted_at IS NULL
        GROUP BY 1 ORDER BY 1 DESC
        """
    ).fetchall()
