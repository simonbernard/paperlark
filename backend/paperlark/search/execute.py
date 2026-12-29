"""Runs a search plan: filters select the documents, words and meaning rank them.

Filters, scope, and exact phrases decide which documents qualify
(`conditions`). Among them, up to three ranked lists are fused with Reciprocal
Rank Fusion: pages by full text, file names and attribute values by whole words,
and text chunks by embedding distance. A plan without words lists every
qualifying document, those its meaning ranks first, the others by date.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.core.embeddings import min_similarity, vector_literal
from paperlark.search import results
from paperlark.search.conditions import DOCUMENT_DATE, Conditions, Scope, conditions_for
from paperlark.search.plan import Filter, SearchPlan

Row = dict[str, Any]
# Candidates per ranked list; ranked results come only from these.
CANDIDATES = 100
# Reciprocal Rank Fusion: score = sum of 1 / (K + rank) over the lists that rank a document.
RRF_K = 60
# Shorter words match too much to rank by.
MIN_WORD = 2


def terms(text: str) -> list[str]:
    """Distinct lowercase words in order: letters and digits, as `paperlark_words` splits values."""
    return list(dict.fromkeys(re.findall(r"[^\W_]+", text.lower())))


def tsquery(words: Sequence[str]) -> str:
    """Any of the words, each as a whole word: "men" does not find "Menge".

    Words are letters and digits only, so they need no escaping. Search by meaning
    finds the variants, such as "Rechnungen" for "Rechnung".
    """
    return " | ".join(f"'{word}'" for word in words)


# Ranked lists ------------------------------------------------------------------


@dataclass(frozen=True)
class Chunk:
    document_id: UUID
    text: str


def by_pages(connection: Connection[Row], conditions: Conditions, query: str) -> list[UUID]:
    rows = connection.execute(
        f"""
        SELECT d.id FROM documents AS d
        JOIN analysis_pages AS p ON p.analysis_id = d.analysis_id
        CROSS JOIN to_tsquery('simple', %(tsquery)s) AS q(query)
        WHERE {conditions.where()} AND p.search @@ q.query
        GROUP BY d.id
        ORDER BY max(ts_rank_cd(p.search, q.query)) DESC, d.id
        LIMIT %(limit)s
        """,
        {**conditions.params, "tsquery": query, "limit": CANDIDATES},
    ).fetchall()
    return [row["id"] for row in rows]


def by_features(connection: Connection[Row], conditions: Conditions, words: list[str]) -> list[UUID]:
    """File names and attribute values (partner, numbers, subject, ...) containing the words as whole
    words, found through the indexes on `paperlark_words`; the more words, the higher."""
    words = [word for word in words if len(word) >= MIN_WORD]
    if not words:
        return []
    rows = connection.execute(
        f"""
        WITH q AS (SELECT to_tsquery('simple', %(tsquery)s) AS query),
        found AS (
            SELECT d.id FROM documents AS d, q WHERE paperlark_words(d.filename) @@ q.query
            UNION
            SELECT d.id FROM analysis_attributes AS a
            JOIN documents AS d ON d.analysis_id = a.analysis_id, q
            WHERE paperlark_words(a.value) @@ q.query
        )
        SELECT d.id, (
            SELECT count(*) FROM unnest(%(words)s::text[]) AS w(word)
            WHERE v.words @@ to_tsquery('simple', quote_literal(w.word))
        ) AS rank
        FROM found JOIN documents AS d ON d.id = found.id
        CROSS JOIN LATERAL (
            SELECT paperlark_words(d.filename || ' ' || coalesce(
                (SELECT string_agg(a.value, ' ') FROM analysis_attributes AS a WHERE a.analysis_id = d.analysis_id),
                ''
            )) AS words
        ) AS v
        WHERE {conditions.where()}
        ORDER BY rank DESC, d.id
        LIMIT %(limit)s
        """,
        {**conditions.params, "tsquery": tsquery(words), "words": words, "limit": CANDIDATES},
    ).fetchall()
    return [row["id"] for row in rows]


def by_meaning(
    connection: Connection[Row], conditions: Conditions, vector: list[float], model: str,
) -> list[Chunk]:
    """Documents by their closest chunk, closest first, each with the text of its closest page
    chunk for the passage, or of its facts if no page comes close enough."""
    with connection.transaction():
        # Keep scanning the HNSW index until enough chunks pass the filters.
        connection.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        connection.execute("SET LOCAL hnsw.ef_search = 100")
        rows = connection.execute(
            f"""
            SELECT d.id, c.text, c.page_from, 1 - (c.embedding <=> %(vector)s::vector) AS similarity
            FROM analysis_chunks AS c
            JOIN documents AS d ON d.analysis_id = c.analysis_id
            WHERE c.model = %(model)s AND {conditions.where()}
            ORDER BY c.embedding <=> %(vector)s::vector
            LIMIT %(limit)s
            """,
            {**conditions.params, "vector": vector_literal(vector), "model": model, "limit": CANDIDATES * 3},
        ).fetchall()
    # Relaxed order may return chunks slightly out of order.
    found = [row for row in sorted(rows, key=lambda row: -row["similarity"]) if row["similarity"] >= min_similarity(model)]
    order = list(dict.fromkeys(row["id"] for row in found))[:CANDIDATES]
    texts: dict[UUID, str] = {}
    for row in found:
        if row["page_from"] is not None and row["id"] not in texts:
            texts[row["id"]] = row["text"]
    for row in found:
        texts.setdefault(row["id"], row["text"])
    return [Chunk(document_id, texts[document_id]) for document_id in order]


def fuse(lists: list[list[UUID]]) -> list[UUID]:
    """Reciprocal Rank Fusion of the ranked lists, best first."""
    scores: dict[UUID, float] = {}
    for ids in lists:
        for rank, document_id in enumerate(ids, start=1):
            scores[document_id] = scores.get(document_id, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores, key=lambda document_id: (-scores[document_id], str(document_id)))


# Ordering ----------------------------------------------------------------------


def listed(
    connection: Connection[Row], conditions: Conditions, sort: str, first: list[UUID], limit: int, offset: int,
) -> tuple[list[UUID], int]:
    """One page of every qualifying document: by relevance those in `first` in its order, then the
    others by date; newest or oldest first by date alone. Paged in SQL."""
    direction = "ASC" if sort == "oldest" else "DESC"
    position = "r.position ASC NULLS LAST, " if sort == "relevance" else ""
    rows = connection.execute(
        f"""
        SELECT d.id, count(*) OVER () AS total
        FROM documents AS d
        LEFT JOIN unnest(%(first)s::uuid[]) WITH ORDINALITY AS r(id, position) ON r.id = d.id
        WHERE {conditions.where()}
        ORDER BY {position}{DOCUMENT_DATE} {direction}, d.created_at {direction}, d.id
        LIMIT %(limit)s OFFSET %(offset)s
        """,
        {**conditions.params, "first": first, "limit": limit, "offset": offset},
    ).fetchall()
    if rows:
        return [row["id"] for row in rows], rows[0]["total"]
    total = connection.execute(
        f"SELECT count(*) AS total FROM documents AS d WHERE {conditions.where()}", conditions.params,
    ).fetchone()
    return [], total["total"] if total else 0


def by_date(connection: Connection[Row], ids: list[UUID], sort: str) -> list[UUID]:
    direction = "ASC" if sort == "oldest" else "DESC"
    rows = connection.execute(
        f"""
        SELECT d.id FROM documents AS d WHERE d.id = ANY(%s)
        ORDER BY {DOCUMENT_DATE} {direction}, d.created_at {direction}, d.id
        """,
        (ids,),
    ).fetchall()
    return [row["id"] for row in rows]


def narrowing(
    connection: Connection[Row], plan: SearchPlan, conditions: Conditions, total: int, among: list[UUID] | None,
) -> list[tuple[Filter, int]]:
    """The suggestions that keep some but not all results, counted in one query; `among` are the
    ranked results, if any, else every qualifying document is a result."""
    if total < 2 or not plan.suggested:
        return []
    counts = ", ".join(
        f"count(*) FILTER (WHERE {conditions.fragment(connection, item)}) AS s{index}"
        for index, item in enumerate(plan.suggested)
    )
    within = " AND d.id = ANY(%(among)s)" if among is not None else ""
    row = connection.execute(
        f"SELECT {counts} FROM documents AS d WHERE {conditions.where()}{within}",
        {**conditions.params, "among": among},
    ).fetchone()
    found = [(item, row[f"s{index}"]) for index, item in enumerate(plan.suggested)] if row else []
    return [(item, count) for item, count in found if 0 < count < total]


# Running -----------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    results: list[Row]
    total: int
    # Suggested filters that narrow the results, with how many results each keeps.
    narrowing: list[tuple[Filter, int]] = field(default_factory=list)


def run(
    connection: Connection[Row], plan: SearchPlan, scope: Scope, vector: list[float] | None,
    model: str, limit: int, offset: int,
) -> Page:
    """One page of results; `vector` embeds `plan.semantic` with `model`."""
    conditions = conditions_for(connection, plan, scope)
    words = terms(plan.text)
    # Passages mark the words and the exact phrases.
    marked = tsquery(list(dict.fromkeys(words + terms(" ".join(plan.exact)))))
    chunks = by_meaning(connection, conditions, vector, model) if vector is not None else []
    closest = {chunk.document_id: chunk.text for chunk in chunks}

    if not plan.ranked() or (not words and (plan.filters or plan.exact)):
        # Filters without words say what is wanted ("alle Bestellungen aus 2026"): every match is a
        # result, the meaning only orders them.
        ids, total = listed(connection, conditions, plan.sort, list(closest), limit, offset)
        page = results.describe(connection, ids, marked, closest)
        return Page(page, total, narrowing(connection, plan, conditions, total, None))

    lists = [list(closest)] if closest else []
    if words:
        lists += [by_pages(connection, conditions, tsquery(words)), by_features(connection, conditions, words)]
    ordered = fuse(lists)
    if plan.sort != "relevance":
        ordered = by_date(connection, ordered, plan.sort)
    page = results.describe(connection, ordered[offset:offset + limit], marked, closest)
    return Page(page, len(ordered), narrowing(connection, plan, conditions, len(ordered), ordered))
