"""Reading what facts depend on, and reading and writing the facts of an analysis."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from paperlark.pipeline import analysis
from paperlark.pipeline.facts.prompt import CORE_KEYS, AttributeKey, FactsInput
from paperlark.pipeline.store import Row, require_content
from paperlark.pipeline.types import Library

MAX_TAGS = 100
# A tag the prompt offers for reuse: one used once may be a slip, and would spread.
MIN_TAG_USES = 2


def load_input(connection: Connection[Row], run_id: UUID, library: Library) -> FactsInput:
    """The run's pages, and the vocabulary of its library: attribute keys and frequent tags."""
    settings = connection.execute("SELECT language, profile FROM settings").fetchone()
    content = require_content(connection, run_id)
    pages = analysis.load_pages(connection, run_id)
    if not pages:
        raise ValueError("Read the content before extracting facts")
    keys = connection.execute(
        """
        SELECT key, value_type, description, builtin FROM attribute_keys
        WHERE NOT key = ANY(%s) ORDER BY builtin DESC, key
        """,
        (list(CORE_KEYS),),
    ).fetchall()
    tags = connection.execute(
        """
        SELECT t.tag FROM analysis_tags AS t JOIN documents AS d ON d.analysis_id = t.analysis_id
        WHERE d.library = %s AND d.deleted_at IS NULL
        GROUP BY t.tag HAVING count(DISTINCT d.id) >= %s
        ORDER BY count(*) DESC, t.tag LIMIT %s
        """,
        (library, MIN_TAG_USES, MAX_TAGS),
    ).fetchall()
    return FactsInput(
        language=settings["language"] if settings else "de",
        profile=settings["profile"] if settings else "",
        pages=pages,
        keys=tuple(
            AttributeKey(row["key"], row["value_type"], row["description"], row["builtin"])
            for row in keys
        ),
        tags=tuple(row["tag"] for row in tags),
        extension=PurePosixPath(content.archive_path).suffix,
        captured_at=content.captured_at,
        position=position(content.technical),
    )


def position(technical: Mapping[str, Any] | None) -> tuple[float, float] | None:
    gps = (technical or {}).get("gps")
    if not isinstance(gps, dict):
        return None
    return float(gps["latitude"]), float(gps["longitude"])


def load_facts(connection: Connection[Row], run_id: UUID) -> dict[str, Any]:
    """Attributes, tags, and the proposed file name of an analysis."""
    row = connection.execute(
        "SELECT proposed_filename FROM analyses WHERE id = %s", (run_id,),
    ).fetchone()
    attributes = connection.execute(
        """
        SELECT key, value, value_date, value_number FROM analysis_attributes
        WHERE analysis_id = %s ORDER BY key = ANY(%s) DESC, key
        """,
        (run_id, list(CORE_KEYS)),
    ).fetchall()
    tags = connection.execute(
        "SELECT tag FROM analysis_tags WHERE analysis_id = %s ORDER BY tag", (run_id,),
    ).fetchall()
    return {
        "filename": row["proposed_filename"] if row else None,
        "attributes": [
            {
                "key": item["key"], "value": item["value"],
                "value_date": item["value_date"].isoformat() if item["value_date"] else None,
                "value_number": str(item["value_number"]) if item["value_number"] is not None else None,
            }
            for item in attributes
        ],
        "tags": [item["tag"] for item in tags],
    }


def save_facts(
    connection: Connection[Row], run_id: UUID, library: Library, facts: dict[str, Any],
    model: str, prompt_version: int,
) -> None:
    """Replace the analysis' facts and record the model and prompt they came from."""
    analysis.ensure(connection, run_id, library)
    for key in facts["new_keys"]:
        connection.execute(
            """
            INSERT INTO attribute_keys (key, value_type, description, labels)
            VALUES (%s, %s, %s, %s) ON CONFLICT (tenant_id, key) DO NOTHING
            """,
            (key["key"], key["value_type"], key["description"], Jsonb(key["labels"])),
        )
    connection.execute("DELETE FROM analysis_attributes WHERE analysis_id = %s", (run_id,))
    connection.execute("DELETE FROM analysis_tags WHERE analysis_id = %s", (run_id,))
    with connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO analysis_attributes (analysis_id, key, value, value_date, value_number)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [
                (run_id, item["key"], item["value"], item["value_date"], item["value_number"])
                for item in facts["attributes"]
            ],
        )
        cursor.executemany(
            "INSERT INTO analysis_tags (analysis_id, tag) VALUES (%s, %s)",
            [(run_id, tag) for tag in facts["tags"]],
        )
    connection.execute(
        """
        UPDATE analyses SET proposed_filename = %s, facts_model = %s,
            facts_prompt_version = %s, updated_at = now()
        WHERE id = %s
        """,
        (facts["filename"], model, prompt_version, run_id),
    )
