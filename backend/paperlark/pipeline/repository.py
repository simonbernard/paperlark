from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from paperlark.pipeline.facts import CORE_KEYS, AttributeKey, FactsInput, Partner
from paperlark.pipeline.ingest import StepResult
from paperlark.pipeline.placement import PlacementInput, unique_filename

# Fields that live in typed columns or in contents instead of step_runs.result.
RUN_COLUMNS = {"step", "status", "error_code", "message"}
CONTENT_FIELDS = {
    "hash_and_store_original": {"sha256", "archive_path", "size_bytes"},
    "extract_technical_data": {"technical_data", "preview_path"},
    "extract_content": {"pages"},
    "extract_facts": {"facts"},
    "create_embeddings": {"chunks"},
}


class UploadRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self.pool = pool

    def create(
        self, upload_id: UUID, metadata: dict[str, Any], received: StepResult
    ) -> None:
        with self.pool.connection(timeout=5) as connection, connection.transaction():
            connection.execute(
                """
                INSERT INTO uploads (id, original_filename, declared_mime_type, size_bytes)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    upload_id, metadata["original_filename"],
                    metadata.get("declared_mime_type"), metadata["size_bytes"],
                ),
            )
            save_run(connection, upload_id, received)

    def get(self, upload_id: UUID) -> dict[str, Any]:
        with self.pool.connection(timeout=5) as connection:
            row = connection.execute(
                """
                SELECT id, original_filename, declared_mime_type, size_bytes, state, content_id
                FROM uploads WHERE id = %s
                """,
                (upload_id,),
            ).fetchone()
        if row is None:
            raise FileNotFoundError("Upload not found")
        return row

    def steps(self, upload_id: UUID) -> dict[str, dict[str, Any]]:
        with self.pool.connection(timeout=5) as connection:
            rows = connection.execute(
                """
                SELECT r.step, r.status, r.result, r.error_code, r.message, u.content_id,
                       c.sha256, c.archive_path, c.size_bytes, c.technical, c.preview_path
                FROM step_runs AS r
                JOIN uploads AS u ON u.id = r.upload_id
                LEFT JOIN contents AS c ON c.id = u.content_id
                WHERE r.upload_id = %s
                """,
                (upload_id,),
            ).fetchall()
            facts = next((
                load_facts(connection, upload_id) for row in rows
                if row["step"] == "extract_facts" and row["status"] == "succeeded"
            ), None)
        results = {}
        for row in rows:
            result = {
                "step": row["step"], "status": row["status"], **(row["result"] or {}),
                "error_code": row["error_code"], "message": row["message"],
            }
            if row["status"] == "succeeded" and row["step"] == "hash_and_store_original":
                result.update(
                    sha256=row["sha256"], archive_path=row["archive_path"],
                    size_bytes=row["size_bytes"],
                )
            if row["status"] == "succeeded" and row["step"] == "extract_technical_data":
                result.update(technical_data=row["technical"], preview_path=row["preview_path"])
            if row["status"] == "succeeded" and row["step"] == "extract_facts" and facts:
                result["facts"] = {**result.get("facts", {}), **facts}
            results[row["step"]] = {key: value for key, value in result.items() if value is not None}
        return results

    def save_step(
        self, upload_id: UUID, result: StepResult, validation: StepResult | None = None
    ) -> StepResult:
        with self.pool.connection(timeout=5) as connection, connection.transaction():
            if connection.execute(
                "SELECT 1 FROM uploads WHERE id = %s FOR UPDATE", (upload_id,)
            ).fetchone() is None:
                raise FileNotFoundError("Upload not found")
            if result.step == "identify_and_validate":
                connection.execute(
                    "UPDATE uploads SET state = %s, updated_at = now() WHERE id = %s",
                    ("failed" if result.status == "failed" else "processing", upload_id),
                )
            if result.status == "succeeded" and result.step == "hash_and_store_original":
                if validation is None or validation.format is None or validation.mime_type is None:
                    raise ValueError("Stored originals require a validated format")
                content = connection.execute(
                    """
                    INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (sha256) DO UPDATE SET updated_at = now()
                    RETURNING id
                    """,
                    (
                        uuid4(), result.sha256, result.size_bytes,
                        validation.format, validation.mime_type, result.archive_path,
                    ),
                ).fetchone()
                assert content is not None
                connection.execute(
                    "UPDATE uploads SET content_id = %s, updated_at = now() WHERE id = %s",
                    (content["id"], upload_id),
                )
            if result.status == "succeeded" and result.step == "extract_technical_data":
                if connection.execute(
                    """
                    UPDATE contents AS c
                    SET technical = %s, preview_path = %s, updated_at = now()
                    FROM uploads AS u
                    WHERE u.id = %s AND c.id = u.content_id
                    RETURNING c.id
                    """,
                    (Jsonb(result.technical_data), result.preview_path, upload_id),
                ).fetchone() is None:
                    raise ValueError("Technical data requires a stored original")
            if (
                result.status == "succeeded" and result.step == "extract_content"
                and result.pages is not None
            ):
                content = connection.execute(
                    "SELECT content_id FROM uploads WHERE id = %s", (upload_id,)
                ).fetchone()
                if content is None or content["content_id"] is None:
                    raise ValueError("Content extraction requires a stored original")
                connection.execute(
                    "DELETE FROM content_pages WHERE content_id = %s", (content["content_id"],)
                )
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO content_pages (content_id, page, text, description, source, model)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                content["content_id"], page["page"], page["text"],
                                page.get("description"), page["source"], page.get("model"),
                            )
                            for page in result.pages
                        ],
                    )
            if result.status == "succeeded" and result.step == "extract_content" and result.kind:
                connection.execute(
                    """
                    UPDATE contents AS c SET kind = %s, updated_at = now()
                    FROM uploads AS u WHERE u.id = %s AND c.id = u.content_id
                    """,
                    (result.kind, upload_id),
                )
            if result.status == "succeeded" and result.step == "extract_facts":
                save_facts(connection, upload_id, result)
            if result.status == "succeeded" and result.step == "place_document":
                result = save_placement(connection, upload_id, result)
            if (
                result.status == "succeeded" and result.step == "create_embeddings"
                and result.chunks is not None
            ):
                save_chunks(connection, upload_id, result)
            save_run(connection, upload_id, result)
        return result

    def content_summary(self, upload_id: UUID) -> tuple[dict[str, int], str] | None:
        """Page sources and kind already extracted for this upload's bytes, if any."""
        with self.pool.connection(timeout=5) as connection:
            rows = connection.execute(
                """
                SELECT p.source, c.kind, count(*) AS count
                FROM uploads AS u
                JOIN contents AS c ON c.id = u.content_id
                JOIN content_pages AS p ON p.content_id = c.id
                WHERE u.id = %s AND c.kind IS NOT NULL
                GROUP BY p.source, c.kind
                """,
                (upload_id,),
            ).fetchall()
        if not rows:
            return None
        return {row["source"]: row["count"] for row in rows}, rows[0]["kind"]

    def facts(self, upload_id: UUID) -> dict[str, Any] | None:
        """Facts already extracted for identical bytes, if a document carries them."""
        with self.pool.connection(timeout=5) as connection:
            row = connection.execute(
                """
                SELECT c.kind, r.result -> 'facts' ->> 'filename' AS filename
                FROM uploads AS u
                JOIN contents AS c ON c.id = u.content_id
                JOIN uploads AS other ON other.content_id = c.id AND other.id <> u.id
                JOIN step_runs AS r ON r.upload_id = other.id
                    AND r.step = 'extract_facts' AND r.status = 'succeeded'
                WHERE u.id = %s AND r.result -> 'facts' ->> 'filename' IS NOT NULL AND EXISTS (
                    SELECT 1 FROM content_attributes AS a
                    WHERE a.content_id = c.id AND a.key = 'document_type'
                )
                ORDER BY r.finished_at DESC LIMIT 1
                """,
                (upload_id,),
            ).fetchone()
            if row is None:
                return None
            facts = load_facts(connection, upload_id)
        return {
            **facts, "kind": row["kind"], "new_partner_name": None, "new_keys": [],
            "filename": row["filename"],
        }

    def facts_input(self, upload_id: UUID) -> FactsInput:
        with self.pool.connection(timeout=5) as connection:
            settings = connection.execute("SELECT language, profile FROM settings").fetchone()
            upload = connection.execute(
                """
                SELECT u.original_filename, u.created_at, c.kind, c.archive_path, c.technical
                FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
                WHERE u.id = %s
                """,
                (upload_id,),
            ).fetchone()
            if upload is None:
                raise ValueError("Extracting facts requires a stored original")
            pages = connection.execute(
                """
                SELECT p.page, p.text, p.description
                FROM uploads AS u JOIN content_pages AS p ON p.content_id = u.content_id
                WHERE u.id = %s ORDER BY p.page
                """,
                (upload_id,),
            ).fetchall()
            partners = connection.execute(
                "SELECT id, name, aliases FROM partners ORDER BY lower(name) LIMIT 500"
            ).fetchall()
            keys = connection.execute(
                """
                SELECT key, value_type, description FROM attribute_keys
                WHERE NOT key = ANY(%s) ORDER BY builtin DESC, key
                """,
                (list(CORE_KEYS),),
            ).fetchall()
            tags = connection.execute(
                """
                SELECT tag FROM content_tags GROUP BY tag
                ORDER BY count(*) DESC, tag LIMIT 100
                """
            ).fetchall()
        return FactsInput(
            language=settings["language"] if settings else "de",
            profile=settings["profile"] if settings else "",
            kind=upload["kind"],
            pages=tuple(pages),
            partners=tuple(Partner(row["id"], row["name"], tuple(row["aliases"])) for row in partners),
            keys=tuple(AttributeKey(row["key"], row["value_type"], row["description"]) for row in keys),
            tags=tuple(row["tag"] for row in tags),
            original_filename=upload["original_filename"],
            uploaded_at=upload["created_at"],
            extension=PurePosixPath(upload["archive_path"]).suffix,
            captured_at=(upload["technical"] or {}).get("captured_at_exif"),
        )

    def placement_input(self, upload_id: UUID) -> PlacementInput:
        with self.pool.connection(timeout=5) as connection:
            row = connection.execute(
                """
                SELECT u.created_at, c.kind, p.name AS partner_name, a.value_date,
                       r.result -> 'facts' ->> 'filename' AS filename,
                       d.folder, d.filename AS current_filename
                FROM uploads AS u
                JOIN contents AS c ON c.id = u.content_id
                LEFT JOIN partners AS p ON p.id = c.partner_id
                LEFT JOIN content_attributes AS a
                    ON a.content_id = c.id AND a.key = 'document_date'
                LEFT JOIN step_runs AS r
                    ON r.upload_id = u.id AND r.step = 'extract_facts' AND r.status = 'succeeded'
                LEFT JOIN documents AS d ON d.id = u.document_id
                WHERE u.id = %s
                """,
                (upload_id,),
            ).fetchone()
        if row is None or row["filename"] is None:
            raise ValueError("Run extract_facts before placing the document")
        value_date: date | None = row["value_date"]
        return PlacementInput(
            kind="photo" if row["kind"] == "photo" else "document",
            partner_name=row["partner_name"],
            document_date=value_date,
            uploaded_at=row["created_at"],
            filename=row["filename"],
            folder=row["folder"],
            current_filename=row["current_filename"],
        )

    def chunk_count(self, upload_id: UUID, model: str) -> int | None:
        """Chunks already embedded with this model for the upload's bytes, if any."""
        with self.pool.connection(timeout=5) as connection:
            row = connection.execute(
                """
                SELECT count(*) AS count FROM uploads AS u
                JOIN content_chunks AS ch ON ch.content_id = u.content_id
                WHERE u.id = %s AND ch.model = %s
                """,
                (upload_id, model),
            ).fetchone()
        return row["count"] if row and row["count"] else None

    def search_chunks(self, vector: list[float], model: str, limit: int) -> list[dict[str, Any]]:
        """Chunks closest to the query vector, with the file they belong to."""
        with self.pool.connection(timeout=5) as connection:
            return connection.execute(
                """
                SELECT ch.text, ch.page_from AS page,
                       1 - (ch.embedding <=> %(vector)s::vector) AS score,
                       u.id AS upload_id, u.original_filename, d.kind, d.folder, d.filename
                FROM content_chunks AS ch
                JOIN LATERAL (
                    SELECT id, original_filename FROM uploads
                    WHERE content_id = ch.content_id ORDER BY created_at DESC LIMIT 1
                ) AS u ON true
                LEFT JOIN LATERAL (
                    SELECT kind, folder, filename FROM documents
                    WHERE content_id = ch.content_id ORDER BY created_at LIMIT 1
                ) AS d ON true
                WHERE ch.model = %(model)s
                ORDER BY ch.embedding <=> %(vector)s::vector
                LIMIT %(limit)s
                """,
                {"vector": vector_literal(vector), "model": model, "limit": limit},
            ).fetchall()

    def settings(self) -> dict[str, Any] | None:
        with self.pool.connection(timeout=5) as connection:
            return connection.execute("SELECT language, profile, updated_at FROM settings").fetchone()

    def save_settings(self, language: str, profile: str) -> None:
        with self.pool.connection(timeout=5) as connection:
            connection.execute(
                """
                INSERT INTO settings (language, profile) VALUES (%s, btrim(%s))
                ON CONFLICT (id) DO UPDATE SET
                    language = EXCLUDED.language, profile = EXCLUDED.profile, updated_at = now()
                """,
                (language, profile),
            )

    def content_pages(self, upload_id: UUID) -> list[dict[str, Any]]:
        with self.pool.connection(timeout=5) as connection:
            return connection.execute(
                """
                SELECT p.page, p.text, p.description, p.source, p.model
                FROM uploads AS u JOIN content_pages AS p ON p.content_id = u.content_id
                WHERE u.id = %s ORDER BY p.page
                """,
                (upload_id,),
            ).fetchall()


def load_facts(connection: Connection[Any], upload_id: UUID) -> dict[str, Any]:
    """Partner, attributes, and tags of the upload's bytes."""
    partner = connection.execute(
        """
        SELECT p.id, p.name
        FROM uploads AS u
        JOIN contents AS c ON c.id = u.content_id
        JOIN partners AS p ON p.id = c.partner_id
        WHERE u.id = %s
        """,
        (upload_id,),
    ).fetchone()
    attributes = connection.execute(
        """
        SELECT a.key, a.value, a.value_date, a.value_number, a.source
        FROM uploads AS u JOIN content_attributes AS a ON a.content_id = u.content_id
        WHERE u.id = %s
        ORDER BY a.key = ANY(%s) DESC, a.key
        """,
        (upload_id, list(CORE_KEYS)),
    ).fetchall()
    tags = connection.execute(
        """
        SELECT t.tag FROM uploads AS u JOIN content_tags AS t ON t.content_id = u.content_id
        WHERE u.id = %s ORDER BY t.tag
        """,
        (upload_id,),
    ).fetchall()
    return {
        "partner_id": str(partner["id"]) if partner else None,
        "partner_name": partner["name"] if partner else None,
        "attributes": [
            {
                "key": item["key"], "value": item["value"], "source": item["source"],
                "value_date": item["value_date"].isoformat() if item["value_date"] else None,
                "value_number": str(item["value_number"]) if item["value_number"] is not None else None,
            }
            for item in attributes
        ],
        "tags": [item["tag"] for item in tags],
    }


def save_facts(connection: Connection[Any], upload_id: UUID, result: StepResult) -> None:
    """Store partner, attributes, and tags for the bytes."""
    facts = result.facts
    if facts is None:
        raise ValueError("A successful facts step requires facts")
    upload = connection.execute(
        "SELECT content_id FROM uploads WHERE id = %s", (upload_id,)
    ).fetchone()
    if upload is None or upload["content_id"] is None:
        raise ValueError("Extracting facts requires a stored original")
    content_id = upload["content_id"]
    partner_id = facts["partner_id"]
    if facts["new_partner_name"]:
        connection.execute(
            "INSERT INTO partners (id, name) VALUES (%s, %s) ON CONFLICT (lower(name)) DO NOTHING",
            (uuid4(), facts["new_partner_name"]),
        )
        partner = connection.execute(
            "SELECT id FROM partners WHERE lower(name) = lower(%s)", (facts["new_partner_name"],)
        ).fetchone()
        assert partner is not None
        partner_id = partner["id"]
    if not result.reused:
        for key in facts["new_keys"]:
            connection.execute(
                """
                INSERT INTO attribute_keys (key, value_type, description, labels)
                VALUES (%s, %s, %s, %s) ON CONFLICT (key) DO NOTHING
                """,
                (key["key"], key["value_type"], key["description"], Jsonb(key["labels"])),
            )
        # User corrections survive a new extraction; model values are replaced.
        connection.execute(
            "DELETE FROM content_attributes WHERE content_id = %s AND source = 'model'",
            (content_id,),
        )
        connection.execute("DELETE FROM content_tags WHERE content_id = %s", (content_id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO content_attributes (content_id, key, value, value_date, value_number)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT (content_id, key) DO NOTHING
                """,
                [
                    (content_id, item["key"], item["value"], item["value_date"], item["value_number"])
                    for item in facts["attributes"]
                ],
            )
            cursor.executemany(
                "INSERT INTO content_tags (content_id, tag) VALUES (%s, %s)",
                [(content_id, tag) for tag in facts["tags"]],
            )
    connection.execute(
        "UPDATE contents SET partner_id = %s, updated_at = now() WHERE id = %s",
        (partner_id, content_id),
    )


def save_placement(connection: Connection[Any], upload_id: UUID, result: StepResult) -> StepResult:
    """Create the document at a free location, or point a known document at new content."""
    location = result.location
    if location is None:
        raise ValueError("A successful placement requires a location")
    upload = connection.execute(
        "SELECT content_id, document_id FROM uploads WHERE id = %s", (upload_id,)
    ).fetchone()
    if upload is None or upload["content_id"] is None:
        raise ValueError("Placing a document requires a stored original")
    kind = "photo" if result.kind == "photo" else "document"
    if upload["document_id"] is not None:
        # Known documents keep folder and name; a new version only replaces the content.
        document = connection.execute(
            """
            UPDATE documents SET
                revision = revision + (content_id <> %s)::int,
                content_id = %s, updated_at = now()
            WHERE id = %s
            RETURNING folder, filename
            """,
            (upload["content_id"], upload["content_id"], upload["document_id"]),
        ).fetchone()
        if document is None:
            raise ValueError("The upload's document no longer exists")
        location = {"folder": document["folder"], "filename": document["filename"], "kept": True}
    else:
        folder = str(location["folder"])
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{kind}/{folder.lower()}",)
        )
        taken = {
            row["name"] for row in connection.execute(
                """
                SELECT lower(filename) AS name FROM documents
                WHERE kind = %s AND lower(folder) = lower(%s)
                """,
                (kind, folder),
            ).fetchall()
        }
        filename = unique_filename(str(location["filename"]), taken)
        document_id = uuid4()
        connection.execute(
            """
            INSERT INTO documents (id, content_id, kind, folder, filename)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (document_id, upload["content_id"], kind, folder, filename),
        )
        connection.execute(
            "UPDATE uploads SET document_id = %s WHERE id = %s", (document_id, upload_id),
        )
        location = {"folder": folder, "filename": filename, "kept": False}
    connection.execute(
        "UPDATE uploads SET state = 'filed', updated_at = now() WHERE id = %s", (upload_id,)
    )
    return replace(result, location=location)


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


def save_chunks(connection: Connection[Any], upload_id: UUID, result: StepResult) -> None:
    """Replace the chunks of the upload's bytes."""
    upload = connection.execute(
        "SELECT content_id FROM uploads WHERE id = %s", (upload_id,)
    ).fetchone()
    if upload is None or upload["content_id"] is None:
        raise ValueError("Embeddings require a stored original")
    connection.execute("DELETE FROM content_chunks WHERE content_id = %s", (upload["content_id"],))
    with connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO content_chunks (content_id, chunk, page_from, page_to, text, embedding, model)
            VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
            """,
            [
                (
                    upload["content_id"], chunk["chunk"], chunk["page_from"], chunk["page_to"],
                    chunk["text"], vector_literal(chunk["embedding"]), result.model,
                )
                for chunk in result.chunks or []
            ],
        )


def save_run(connection: Connection[Any], upload_id: UUID, result: StepResult) -> None:
    excluded = RUN_COLUMNS | (
        CONTENT_FIELDS.get(result.step, set()) if result.status == "succeeded" else set()
    )
    extra = {key: value for key, value in result.as_dict().items() if key not in excluded}
    if result.status == "succeeded" and result.step == "extract_facts" and result.facts:
        # Step 7 names new documents after this proposal.
        extra["facts"] = {"filename": result.facts["filename"]}
    connection.execute(
        """
        INSERT INTO step_runs (upload_id, step, status, result, error_code, message, finished_at)
        VALUES (%s, %s, %s, %s, %s, %s, now())
        ON CONFLICT (upload_id, step) DO UPDATE SET
            status = EXCLUDED.status, result = EXCLUDED.result,
            error_code = EXCLUDED.error_code, message = EXCLUDED.message,
            finished_at = EXCLUDED.finished_at, updated_at = now()
        """,
        (
            upload_id, result.step, result.status, Jsonb(extra) if extra else None,
            result.error_code, result.message,
        ),
    )
