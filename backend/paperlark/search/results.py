"""What a search result shows: its name, its folders, and one passage with the matched words.

The passage is the page that matches the words best; without one, the text
chunk closest in meaning.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.library import folders
from paperlark.search.conditions import ACTIVE

Row = dict[str, Any]
PASSAGE_CHARACTERS = 300
START, STOP = "\x01", "\x02"
HEADLINE = f"StartSel={START}, StopSel={STOP}, MaxWords=35, MinWords=12, MaxFragments=2, FragmentDelimiter=\" … \""


def highlighted(snippet: str) -> tuple[str, list[tuple[int, int]]]:
    """Plain text and the [start, end) ranges between the headline markers."""
    text, ranges, start = [], [], None
    length = 0
    for part in re.split(f"([{START}{STOP}])", snippet):
        if part == START:
            start = length
        elif part == STOP:
            if start is not None:
                ranges.append((start, length))
            start = None
        else:
            text.append(part)
            length += len(part)
    return "".join(text), ranges


def text_passages(connection: Connection[Row], ids: list[UUID], tsquery: str) -> dict[UUID, Row]:
    """The best matching page of each document, with the matched words marked."""
    if not ids or not tsquery:
        return {}
    rows = connection.execute(
        """
        SELECT DISTINCT ON (d.id) d.id,
               ts_headline('simple',
                   translate(p.text || E'\n' || coalesce(p.description, ''), %(markers)s, ''),
                   q.query, %(options)s) AS snippet
        FROM documents AS d
        JOIN analysis_pages AS p ON p.analysis_id = d.analysis_id
        CROSS JOIN to_tsquery('simple', %(tsquery)s) AS q(query)
        WHERE d.id = ANY(%(ids)s) AND p.search @@ q.query
        ORDER BY d.id, ts_rank_cd(p.search, q.query) DESC, p.page
        """,
        {"ids": ids, "tsquery": tsquery, "markers": START + STOP, "options": HEADLINE},
    ).fetchall()
    passages = {}
    for row in rows:
        text, ranges = highlighted(" ".join(row["snippet"].split()))
        passages[row["id"]] = {"text": text, "highlights": [list(r) for r in ranges]}
    return passages


def chunk_passage(text: str) -> Row:
    text = " ".join(text.split())
    if len(text) > PASSAGE_CHARACTERS:
        text = text[:PASSAGE_CHARACTERS].rsplit(" ", 1)[0] + " …"
    return {"text": text, "highlights": []}


def describe(
    connection: Connection[Row], ids: list[UUID], tsquery: str, chunks: dict[UUID, str],
) -> list[Row]:
    """The results in the order of `ids`; `chunks` holds the closest text chunk of documents
    found by meaning."""
    if not ids:
        return []
    names = {
        row["id"]: row["filename"]
        for row in connection.execute("SELECT id, filename FROM documents WHERE id = ANY(%s)", (ids,)).fetchall()
    }
    paths = {folder.id: folder.path for folder in folders.all_folders(connection)}
    memberships: dict[UUID, list[Row]] = {}
    for row in connection.execute(
        f"SELECT m.document_id, m.folder_id FROM memberships AS m WHERE m.document_id = ANY(%s) AND {ACTIVE}",
        (ids,),
    ).fetchall():
        memberships.setdefault(row["document_id"], []).append(
            {"id": row["folder_id"], "path": paths.get(row["folder_id"], "")}
        )
    passages = text_passages(connection, ids, tsquery)
    return [
        {
            "id": document_id,
            "filename": names[document_id],
            "folders": sorted(memberships.get(document_id, []), key=lambda item: item["path"].lower()),
            "passage": passages.get(document_id)
            or (chunk_passage(chunks[document_id]) if document_id in chunks else None),
        }
        for document_id in ids if document_id in names
    ]
