"""The user's folders. A folder's path defines what belongs inside; Paperlark fills it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.errors import InvalidInput, UserError
from paperlark.library import changes

Row = dict[str, Any]
MAX_PATH = 1000
INVALID_SEGMENT = re.compile(r"[/\\\x00-\x1f\x7f]")


class FolderConflict(UserError, ValueError):
    """A folder with this name already exists there, or the move would create a cycle."""


class FolderNotFound(UserError, LookupError):
    code = "folder_not_found"


@dataclass(frozen=True)
class Folder:
    id: UUID
    library: Literal["documents", "photos"]
    parent_id: UUID | None
    name: str
    path: str
    description: str | None


def valid_segment(name: str) -> bool:
    return (
        1 <= len(name) <= 255 and name == name.strip() and name not in {".", ".."}
        and INVALID_SEGMENT.search(name) is None
    )


def valid_path(path: str) -> bool:
    """Same rules as the folder name and path constraints: relative, no empty or dot segments."""
    return 1 <= len(path) <= MAX_PATH and all(valid_segment(part) for part in path.split("/"))


def all_folders(connection: Connection[Row], library: str | None = None) -> list[Folder]:
    """All folders with their paths; only one library's tree if given."""
    rows = connection.execute(
        """
        WITH RECURSIVE tree AS (
            SELECT id, library, parent_id, name, description, name AS path
            FROM folders WHERE parent_id IS NULL
            UNION ALL
            SELECT f.id, f.library, f.parent_id, f.name, f.description, t.path || '/' || f.name
            FROM folders AS f JOIN tree AS t ON f.parent_id = t.id
        )
        SELECT * FROM tree WHERE %(library)s::text IS NULL OR library = %(library)s
        ORDER BY library, lower(path)
        """,
        {"library": library},
    ).fetchall()
    return [Folder(**row) for row in rows]


def get(connection: Connection[Row], folder_id: UUID) -> Folder:
    folder = next((item for item in all_folders(connection) if item.id == folder_id), None)
    if folder is None:
        raise FolderNotFound("Folder not found")
    return folder


def path_of(connection: Connection[Row], folder_id: UUID) -> str:
    return get(connection, folder_id).path


def related(path: str, other: str) -> bool:
    """The same folder, or one inside the other: both lie in one branch."""
    path, other = path.lower(), other.lower()
    return path == other or other.startswith(path + "/") or path.startswith(other + "/")


def child(
    connection: Connection[Row], library: str, parent_id: UUID | None, name: str,
) -> UUID | None:
    row = connection.execute(
        """
        SELECT id FROM folders
        WHERE library = %s AND parent_id IS NOT DISTINCT FROM %s AND lower(name) = lower(%s)
        """,
        (library, parent_id, name),
    ).fetchone()
    return row["id"] if row else None


def at_path(connection: Connection[Row], library: str, path: str) -> Folder:
    """The existing folder at this path of a library's tree (case-insensitive)."""
    parent_id: UUID | None = None
    for name in path.split("/"):
        parent_id = child(connection, library, parent_id, name)
        if parent_id is None:
            raise FolderNotFound("Folder not found")
    assert parent_id is not None
    return get(connection, parent_id)


def create(
    connection: Connection[Row], name: str, parent_id: UUID | None = None,
    description: str | None = None, library: str | None = None,
) -> Folder:
    """A new folder; a subfolder belongs to its parent's library, a top-level one to documents by default."""
    changes.lock(connection)
    if not valid_segment(name):
        raise InvalidInput("Invalid folder name", "invalid_folder_name")
    if parent_id is not None:
        parent_library = get(connection, parent_id).library
        if library not in (None, parent_library):
            raise InvalidInput("A subfolder belongs to its parent's library", "folder_in_other_library")
        library = parent_library
    library = library or "documents"
    if child(connection, library, parent_id, name) is not None:
        raise FolderConflict("A folder with this name already exists here", "folder_name_taken")
    folder_id = uuid4()
    connection.execute(
        "INSERT INTO folders (id, library, parent_id, name, description) VALUES (%s, %s, %s, %s, %s)",
        (folder_id, library, parent_id, name, description or None),
    )
    changes.record(connection, "folder.created", folder_id=folder_id)
    return get(connection, folder_id)


def ensure_path(connection: Connection[Row], path: str, library: str = "documents") -> Folder:
    """The folder at this path, creating missing ones (a proposed folder, a photo date folder)."""
    changes.lock(connection)
    if not valid_path(path):
        raise InvalidInput("Invalid folder path", "invalid_folder_path")
    parent_id: UUID | None = None
    for name in path.split("/"):
        existing = child(connection, library, parent_id, name)
        parent_id = existing if existing is not None else create(connection, name, parent_id, library=library).id
    assert parent_id is not None
    return get(connection, parent_id)


UNSET: Any = object()


def update(
    connection: Connection[Row], folder_id: UUID, *, name: str = UNSET,
    description: str | None = UNSET, parent_id: UUID | None = UNSET,
) -> Folder:
    """Rename, describe, or move a folder; the library job matches documents again."""
    changes.lock(connection)
    folder = get(connection, folder_id)
    new_name = folder.name if name is UNSET else name
    new_parent = folder.parent_id if parent_id is UNSET else parent_id
    new_description = folder.description if description is UNSET else (description or None)
    if not valid_segment(new_name):
        raise InvalidInput("Invalid folder name", "invalid_folder_name")
    if (new_name, new_parent, new_description) == (folder.name, folder.parent_id, folder.description):
        return folder
    if new_parent is not None:
        if get(connection, new_parent).library != folder.library:
            raise InvalidInput("A folder stays in its library", "folder_in_other_library")
        if new_parent in subtree(connection, folder_id):
            raise FolderConflict("A folder cannot be moved into itself", "folder_into_itself")
    existing = child(connection, folder.library, new_parent, new_name)
    if existing is not None and existing != folder_id:
        raise FolderConflict("A folder with this name already exists here", "folder_name_taken")
    connection.execute(
        """
        UPDATE folders SET name = %s, parent_id = %s, description = %s, updated_at = now()
        WHERE id = %s
        """,
        (new_name, new_parent, new_description, folder_id),
    )
    # Subfolder paths change with their parent; clients see each new path.
    for item in subtree(connection, folder_id):
        changes.record(connection, "folder.updated" if item == folder_id else "folder.moved", folder_id=item)
    return get(connection, folder_id)


def subtree(connection: Connection[Row], folder_id: UUID) -> list[UUID]:
    rows = connection.execute(
        """
        WITH RECURSIVE tree AS (
            SELECT id FROM folders WHERE id = %s
            UNION ALL
            SELECT f.id FROM folders AS f JOIN tree AS t ON f.parent_id = t.id
        )
        SELECT id FROM tree
        """,
        (folder_id,),
    ).fetchall()
    return [row["id"] for row in rows]


def orphaned_by_deletion(connection: Connection[Row], folder_id: UUID) -> list[UUID]:
    """Documents and photos that are only in this folder or its subfolders."""
    ids = subtree(connection, folder_id)
    rows = connection.execute(
        """
        SELECT m.document_id FROM memberships AS m
        JOIN documents AS d ON d.id = m.document_id
        WHERE m.folder_id = ANY(%s) AND m.kind <> 'rejected' AND NOT m.trashed
            AND d.deleted_at IS NULL
        GROUP BY m.document_id
        HAVING NOT EXISTS (
            SELECT 1 FROM memberships AS other
            WHERE other.document_id = m.document_id AND NOT (other.folder_id = ANY(%s))
                AND other.kind <> 'rejected' AND NOT other.trashed
        )
        """,
        (ids, ids),
    ).fetchall()
    return [row["document_id"] for row in rows]


def delete(connection: Connection[Row], folder_id: UUID) -> list[UUID]:
    """Delete a folder and its subfolders.

    Documents and photos found nowhere else go to the trash.
    """
    from paperlark.library import documents

    changes.lock(connection)
    get(connection, folder_id)
    orphans = orphaned_by_deletion(connection, folder_id)
    for document_id in orphans:
        documents.soft_delete(connection, document_id)
    removed = subtree(connection, folder_id)
    connection.execute("DELETE FROM folders WHERE id = %s", (folder_id,))
    for item in removed:
        changes.record(connection, "folder.deleted", folder_id=item)
    return orphans
