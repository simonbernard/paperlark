"""What a query may refer to: the tenant's attribute keys, folders, tags, and frequent partners."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from psycopg import Connection

from paperlark.library.folders import Folder, all_folders

Row = dict[str, Any]
TOP_TAGS = 60
TOP_PARTNERS = 60


@dataclass(frozen=True)
class Key:
    key: str
    value_type: Literal["text", "date", "number"]
    description: str
    labels: dict[str, str]


@dataclass(frozen=True)
class Vocabulary:
    language: str
    keys: dict[str, Key]
    folders: tuple[Folder, ...]
    tags: tuple[str, ...] = ()
    partners: tuple[str, ...] = ()

    def key_named(self, name: str) -> Key | None:
        """A key by its name or by one of its labels, ignoring case."""
        lowered = name.strip().lower()
        if lowered in self.keys:
            return self.keys[lowered]
        for key in self.keys.values():
            if lowered in (label.lower() for label in key.labels.values()):
                return key
        return None

    def folder_named(self, name: str) -> Folder | None:
        """A folder by its path, or by the end of its path if only one folder's ends that way."""
        lowered = name.strip().strip("/").lower()
        if not lowered:
            return None
        exact = [folder for folder in self.folders if folder.path.lower() == lowered]
        if exact:
            return exact[0]
        ending = [folder for folder in self.folders if folder.path.lower().endswith("/" + lowered)]
        return ending[0] if len(ending) == 1 else None


def load(connection: Connection[Row], library: str | None = None) -> Vocabulary:
    """The vocabulary; folders only of `library` if given."""
    settings = connection.execute("SELECT language FROM settings").fetchone()
    keys = {
        row["key"]: Key(row["key"], row["value_type"], row["description"], row["labels"])
        for row in connection.execute(
            "SELECT key, value_type, description, labels FROM attribute_keys ORDER BY NOT builtin, key"
        ).fetchall()
    }
    tags = connection.execute(
        """
        SELECT min(t.tag) AS tag FROM analysis_tags AS t
        JOIN documents AS d ON d.analysis_id = t.analysis_id AND d.deleted_at IS NULL
        GROUP BY lower(t.tag) ORDER BY count(*) DESC, lower(t.tag) LIMIT %s
        """,
        (TOP_TAGS,),
    ).fetchall()
    partners = connection.execute(
        """
        SELECT min(a.value) AS value FROM analysis_attributes AS a
        JOIN documents AS d ON d.analysis_id = a.analysis_id AND d.deleted_at IS NULL
        WHERE a.key = 'partner'
        GROUP BY lower(a.value) ORDER BY count(*) DESC, lower(a.value) LIMIT %s
        """,
        (TOP_PARTNERS,),
    ).fetchall()
    return Vocabulary(
        language=settings["language"] if settings else "de",
        keys=keys,
        folders=tuple(all_folders(connection, library)),
        tags=tuple(row["tag"] for row in tags),
        partners=tuple(row["value"] for row in partners),
    )
