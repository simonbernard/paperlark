"""Suggestions for open documents: folders that might fit, or a new folder.

A match replaces a document's suggestions. Whether a suggestion is shown is
derived when reading: only for open documents, never for a folder the user
rejected or a branch the document already lies in, and never for a new folder
that exists by now or that the user dismissed. Accepting or rejecting a
suggestion is an ordinary membership, so suggestions are never cleaned up.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

from paperlark.core.errors import InvalidInput, UserError
from paperlark.library import changes, documents, folders

Row = dict[str, Any]


class SuggestionNotFound(UserError, LookupError):
    code = "suggestion_not_found"


def replace(
    connection: Connection[Row], document_id: UUID, suggested: dict[UUID, str],
    new_folder: tuple[str, str] | None,
) -> None:
    changes.lock(connection)
    connection.execute("DELETE FROM suggestions WHERE document_id = %s", (document_id,))
    rows = [(folder_id, None, reason) for folder_id, reason in suggested.items()]
    if new_folder is not None:
        rows.append((None, new_folder[0], new_folder[1]))
    for position, (folder_id, new_path, reason) in enumerate(rows):
        connection.execute(
            """
            INSERT INTO suggestions (id, document_id, folder_id, new_path, reason, position)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (uuid4(), document_id, folder_id, new_path, reason, position),
        )


def dismissed_paths(connection: Connection[Row]) -> set[str]:
    return {
        row["path"] for row in connection.execute(
            "SELECT lower(path) AS path FROM dismissed_folder_paths",
        ).fetchall()
    }


def visible(
    connection: Connection[Row], document_ids: list[UUID] | None = None,
) -> dict[UUID, list[Row]]:
    """Shown suggestions per open document (all open documents without `document_ids`)."""
    selection = "" if document_ids is None else "AND s.document_id = ANY(%s)"
    rows = connection.execute(
        f"""
        SELECT s.document_id, s.folder_id, s.new_path, s.reason
        FROM suggestions AS s JOIN documents AS d ON d.id = s.document_id
        WHERE ({documents.open_condition()}) {selection}
        ORDER BY s.document_id, s.position
        """,
        () if document_ids is None else (document_ids,),
    ).fetchall()
    if not rows:
        return {}
    ids = list({row["document_id"] for row in rows})
    paths = {folder.id: folder.path for folder in folders.all_folders(connection)}
    existing = {path.lower() for path in paths.values()}
    dismissed = dismissed_paths(connection)
    active: dict[UUID, set[UUID]] = {}
    rejected: dict[UUID, set[UUID]] = {}
    for row in connection.execute(
        "SELECT document_id, folder_id, kind FROM memberships WHERE document_id = ANY(%s) AND NOT trashed",
        (ids,),
    ).fetchall():
        target = rejected if row["kind"] == "rejected" else active
        target.setdefault(row["document_id"], set()).add(row["folder_id"])
    shown: dict[UUID, list[Row]] = {}
    for row in rows:
        document_id, folder_id = row["document_id"], row["folder_id"]
        if folder_id is not None:
            if folder_id in rejected.get(document_id, set()) or any(
                folders.related(paths[folder_id], paths[other])
                for other in active.get(document_id, set())
            ):
                continue
            item = {"folder_id": folder_id, "path": paths[folder_id], "new": False}
        else:
            if row["new_path"].lower() in existing | dismissed:
                continue
            item = {"folder_id": None, "path": row["new_path"], "new": True}
        shown.setdefault(document_id, []).append({**item, "reason": row["reason"]})
    return shown


def proposed_paths(connection: Connection[Row], exclude: UUID | None = None) -> list[str]:
    """New folders currently proposed for open documents other than `exclude`, each once."""
    seen: dict[str, str] = {}
    for document_id, items in visible(connection).items():
        if document_id == exclude:
            continue
        for item in items:
            if item["new"]:
                seen.setdefault(item["path"].lower(), item["path"])
    return sorted(seen.values(), key=str.lower)


def open_documents(connection: Connection[Row], after: list[str] | None, limit: int) -> list[Row]:
    """A page of the documents nobody decided on yet, with their suggestions."""
    rows = documents.list_open(connection, after, limit)
    shown = visible(connection, [row["id"] for row in rows])
    return [{**row, "suggestions": shown.get(row["id"], [])} for row in rows]


def new_folders(connection: Connection[Row]) -> list[Row]:
    """Proposed new folders with the open documents they would hold."""
    groups: dict[str, Row] = {}
    names = {
        row["id"]: row["filename"] for row in connection.execute(
            f"SELECT d.id, d.filename FROM documents AS d WHERE {documents.open_condition()}",
        ).fetchall()
    }
    for document_id, items in visible(connection).items():
        for item in items:
            if item["new"]:
                group = groups.setdefault(item["path"].lower(), {"path": item["path"], "documents": []})
                group["documents"].append({
                    "id": document_id, "name": names.get(document_id), "reason": item["reason"],
                })
    return sorted(groups.values(), key=lambda group: (-len(group["documents"]), group["path"].lower()))


def accept_new_folder(connection: Connection[Row], path: str) -> folders.Folder:
    """Create the proposed folder and put every document it was proposed for into it."""
    changes.lock(connection)
    group = next(
        (item for item in new_folders(connection) if item["path"].lower() == path.strip("/").lower()),
        None,
    )
    if group is None:
        raise SuggestionNotFound("No document waits for this new folder")
    folder = folders.ensure_path(connection, group["path"])
    for document in group["documents"]:
        documents.put_in_folder(connection, document["id"], folder.id)
    return folder


def dismiss_new_folder(connection: Connection[Row], path: str) -> None:
    changes.lock(connection)
    path = path.strip("/")
    if not folders.valid_path(path):
        raise InvalidInput("Invalid folder path", "invalid_folder_path")
    connection.execute(
        "INSERT INTO dismissed_folder_paths (path) VALUES (%s) ON CONFLICT DO NOTHING", (path,),
    )
