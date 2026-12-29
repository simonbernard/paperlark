"""A search plan's filters and scope as SQL conditions on `documents AS d`.

Only a validated `SearchPlan` reaches this module; every value is a query parameter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.library import folders
from paperlark.search.plan import (
    DateAttribute, DateRange, DocumentTypes, Filter, InFolder, InLibrary, NumberAttribute, SearchPlan,
    Tag, TextAttribute,
)

Row = dict[str, Any]
ACTIVE = "m.kind <> 'rejected' AND NOT m.trashed"
# The document's date: the date it states, else the day a photo was taken, else the day it arrived.
DOCUMENT_DATE = """coalesce(
    (SELECT a.value_date FROM analysis_attributes AS a
     WHERE a.analysis_id = d.analysis_id AND a.key = 'document_date'),
    d.taken_on, d.created_at::date)"""


@dataclass(frozen=True)
class Scope:
    """Where to search: one library or both, optionally one folder with its subfolders or the
    inbox (a flag on the document, not a folder); the trash instead of the library if `deleted`."""

    library: str | None = None
    folder_id: UUID | None = None
    inbox: bool = False
    deleted: bool = False


@dataclass
class Conditions:
    sql: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)

    def add(self, sql: str, **params: Any) -> None:
        """`sql` names its parameters as {name}; they are renamed to stay unique."""
        names = {name: f"f{len(self.params) + index}" for index, name in enumerate(params)}
        self.sql.append(sql.format(**{name: f"%({renamed})s" for name, renamed in names.items()}))
        self.params.update({names[name]: value for name, value in params.items()})

    def where(self) -> str:
        return " AND ".join(self.sql)

    def fragment(self, connection: Connection[Row], item: Filter) -> str:
        """The SQL of one more filter, its parameters added here, without adding it to the conditions."""
        before = len(self.sql)
        add_filter(connection, self, item)
        sql = " AND ".join(self.sql[before:])
        del self.sql[before:]
        return sql


def like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def attribute(condition: str) -> str:
    return (
        "EXISTS (SELECT 1 FROM analysis_attributes AS a "
        f"WHERE a.analysis_id = d.analysis_id AND {condition})"
    )


def bounds(column: str, item: DateAttribute | NumberAttribute | DateRange) -> tuple[str, dict[str, Any]]:
    parts, params = [], {}
    if item.min is not None:
        parts.append(f"{column} >= {{low}}")
        params["low"] = item.min
    if item.max is not None:
        parts.append(f"{column} <= {{high}}")
        params["high"] = item.max
    return " AND ".join(parts), params


def add_filter(connection: Connection[Row], conditions: Conditions, item: Filter) -> None:
    if isinstance(item, TextAttribute):
        conditions.add(
            attribute("a.key = {key} AND (a.value ILIKE {like} OR {value} <%% a.value)"),
            key=item.key, like=like(item.value), value=item.value,
        )
    elif isinstance(item, DateAttribute):
        sql, params = bounds("a.value_date", item)
        conditions.add(attribute("a.key = {key} AND " + sql), key=item.key, **params)
    elif isinstance(item, NumberAttribute):
        sql, params = bounds("a.value_number", item)
        conditions.add(attribute("a.key = {key} AND " + sql), key=item.key, **params)
    elif isinstance(item, DocumentTypes):
        conditions.add(attribute("a.key = 'document_type' AND a.value = ANY({types})"), types=list(item.values))
    elif isinstance(item, Tag):
        conditions.add(
            "EXISTS (SELECT 1 FROM analysis_tags AS t WHERE t.analysis_id = d.analysis_id "
            "AND (lower(t.tag) = lower({value}) OR {value} <%% t.tag))",
            value=item.value,
        )
    elif isinstance(item, InFolder):
        add_folder(connection, conditions, item.folder_id)
    elif isinstance(item, InLibrary):
        conditions.add("d.library = {library}", library=item.value)
    elif isinstance(item, DateRange):
        sql, params = bounds(DOCUMENT_DATE, item)
        conditions.add(sql, **params)


def add_folder(connection: Connection[Row], conditions: Conditions, folder_id: UUID) -> None:
    conditions.add(
        f"EXISTS (SELECT 1 FROM memberships AS m WHERE m.document_id = d.id AND {ACTIVE} "
        "AND m.folder_id = ANY({folders}))",
        folders=folders.subtree(connection, folder_id),
    )


def conditions_for(connection: Connection[Row], plan: SearchPlan, scope: Scope) -> Conditions:
    deleted = "d.deleted_at IS NOT NULL" if scope.deleted else "d.deleted_at IS NULL"
    conditions = Conditions([deleted, "d.analysis_id IS NOT NULL"])
    if scope.inbox:
        conditions.add("d.inbox")
    if scope.library is not None:
        conditions.add("d.library = {library}", library=scope.library)
    if scope.folder_id is not None:
        add_folder(connection, conditions, scope.folder_id)
    for item in plan.filters:
        add_filter(connection, conditions, item)
    for phrase in plan.exact:
        conditions.add(
            "(EXISTS (SELECT 1 FROM analysis_pages AS p WHERE p.analysis_id = d.analysis_id "
            "AND p.search @@ phraseto_tsquery('simple', {phrase})) "
            "OR d.filename ILIKE {like} OR " + attribute("a.value ILIKE {like}") + ")",
            phrase=phrase, like=like(phrase),
        )
    return conditions
