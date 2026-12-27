"""What Paperlark knows about the user's folders, and when a document must be matched again.

The knowledge is everything the match prompt shows about the folders: paths,
descriptions, a profile learned from what the user filed by hand, and example
file names. Two fingerprints summarize it. A match stores the fingerprints it
saw; comparing them with the current ones tells exactly which documents are
stale, whatever the order in which changes and matches commit.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.library.documents import matchable_condition, open_condition
from paperlark.library.folders import Folder, all_folders

Row = dict[str, Any]
TOP_PARTNERS = 5
TOP_TYPES = 3
TOP_TAGS = 5
EXAMPLES = 3


@dataclass(frozen=True)
class Profile:
    """What the user typically filed by hand into a folder, most frequent first."""

    partners: tuple[tuple[str, int], ...] = ()
    document_types: tuple[tuple[str, int], ...] = ()
    tags: tuple[tuple[str, int], ...] = ()

    def describe(self) -> str:
        parts = [
            f"{label} " + ", ".join(f"{name} ({count})" for name, count in values)
            for label, values in (
                ("partners", self.partners), ("types", self.document_types), ("tags", self.tags),
            )
            if values
        ]
        return "; ".join(parts)


@dataclass(frozen=True)
class Knowledge:
    folders: tuple[Folder, ...]
    profiles: dict[UUID, Profile] = field(default_factory=dict)
    examples: dict[UUID, tuple[str, ...]] = field(default_factory=dict)

    @property
    def definitions(self) -> str:
        """Fingerprint of what the user defined: changes match every document again."""
        return digest([(str(folder.id), folder.path, folder.description) for folder in self.folders])

    @property
    def fingerprint(self) -> str:
        """Fingerprint of everything the prompt shows: changes match open documents again."""
        return digest([
            (
                str(folder.id), folder.path, folder.description,
                self.profiles.get(folder.id, Profile()).describe(),
                list(self.examples.get(folder.id, ())),
            )
            for folder in self.folders
        ])

    def render(self) -> str:
        """The folder list of the match prompt."""
        lines = []
        for folder in self.folders:
            lines.append(f"- path: {json.dumps(folder.path, ensure_ascii=False)}")
            if folder.description:
                lines.append(f"  description: {folder.description}")
            profile = self.profiles.get(folder.id, Profile()).describe()
            if profile:
                lines.append(f"  typical: {profile}")
            if self.examples.get(folder.id):
                names = ", ".join(json.dumps(name, ensure_ascii=False) for name in self.examples[folder.id])
                lines.append(f"  recent files: {names}")
        return "\n".join(lines)


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


# Active manual memberships of documents that are not deleted: what the user confirmed.
CONFIRMED_FROM = "memberships AS m JOIN documents AS d ON d.id = m.document_id"
CONFIRMED_WHERE = (
    "m.kind = 'manual' AND NOT m.trashed AND d.deleted_at IS NULL AND d.library = 'documents'"
)


def counted(connection: Connection[Row], value_sql: str, joins: str, limit: int) -> dict[UUID, tuple[tuple[str, int], ...]]:
    rows = connection.execute(
        f"""
        SELECT m.folder_id, {value_sql} AS value, count(*) AS count
        FROM {CONFIRMED_FROM} {joins}
        WHERE {CONFIRMED_WHERE}
        GROUP BY m.folder_id, value
        ORDER BY m.folder_id, count(*) DESC, value
        """
    ).fetchall()
    result: dict[UUID, list[tuple[str, int]]] = {}
    for row in rows:
        values = result.setdefault(row["folder_id"], [])
        if len(values) < limit:
            values.append((row["value"], row["count"]))
    return {key: tuple(values) for key, values in result.items()}


def profiles(connection: Connection[Row]) -> dict[UUID, Profile]:
    partners = counted(
        connection, "a.value",
        "JOIN analysis_attributes AS a ON a.analysis_id = d.analysis_id AND a.key = 'partner'",
        TOP_PARTNERS,
    )
    types = counted(
        connection, "a.value",
        "JOIN analysis_attributes AS a ON a.analysis_id = d.analysis_id AND a.key = 'document_type'",
        TOP_TYPES,
    )
    tags = counted(
        connection, "t.tag", "JOIN analysis_tags AS t ON t.analysis_id = d.analysis_id", TOP_TAGS,
    )
    return {
        folder_id: Profile(
            partners.get(folder_id, ()), types.get(folder_id, ()), tags.get(folder_id, ()),
        )
        for folder_id in set(partners) | set(types) | set(tags)
    }


def examples(connection: Connection[Row]) -> dict[UUID, tuple[str, ...]]:
    """The names of the documents the user filed last, per folder."""
    rows = connection.execute(
        f"""
        SELECT folder_id, filename FROM (
            SELECT m.folder_id, m.filename, row_number() OVER (
                PARTITION BY m.folder_id ORDER BY m.updated_at DESC, m.document_id
            ) AS n
            FROM {CONFIRMED_FROM} WHERE {CONFIRMED_WHERE}
        ) AS recent WHERE n <= %s
        ORDER BY folder_id, n
        """,
        (EXAMPLES,),
    ).fetchall()
    result: dict[UUID, list[str]] = {}
    for row in rows:
        result.setdefault(row["folder_id"], []).append(row["filename"])
    return {key: tuple(values) for key, values in result.items()}


def load(connection: Connection[Row]) -> Knowledge:
    return Knowledge(tuple(all_folders(connection, "documents")), profiles(connection), examples(connection))


def stale(connection: Connection[Row], knowledge: Knowledge) -> list[UUID]:
    """Documents to match again: never matched, other definitions, or open with other knowledge."""
    rows = connection.execute(
        f"""
        SELECT d.id FROM documents AS d
        WHERE {matchable_condition()} AND (
            d.matched_definitions IS DISTINCT FROM %s
            OR (({open_condition()}) AND d.matched_knowledge IS DISTINCT FROM %s)
        )
        ORDER BY ({open_condition()}) DESC, d.id
        """,
        (knowledge.definitions, knowledge.fingerprint),
    ).fetchall()
    return [row["id"] for row in rows]
