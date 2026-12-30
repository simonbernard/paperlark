"""The owner's filing settings: the tenant's language and a description used in prompts.

The language is what Paperlark writes descriptions, tags, facts, and file names in.
It is fixed once the library holds a document, so all generated text stays in one
language; changing it would mean translating what was written before.
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection

from paperlark.core.errors import UserError
from paperlark.db.tenancy import TenantPool

Row = dict[str, Any]
DEFAULT_LANGUAGE = "de"


def load_profile(pool: TenantPool) -> dict[str, Any] | None:
    with pool.connection(timeout=5) as connection:
        return connection.execute("SELECT language, profile, updated_at FROM settings").fetchone()


def language(pool: TenantPool) -> str:
    """The tenant's language: what Paperlark writes descriptions, tags, and facts in."""
    saved = load_profile(pool)
    return saved["language"] if saved else DEFAULT_LANGUAGE


class LanguageLocked(UserError, ValueError):
    """The library holds documents written in the current language."""

    code = "language_locked"


def holds_documents(connection: Connection[Row]) -> bool:
    """Whether any document, also one in the trash, was analyzed in the current language."""
    return connection.execute("SELECT EXISTS (SELECT 1 FROM documents) AS held").fetchone()["held"]


def language_locked(pool: TenantPool) -> bool:
    with pool.connection(timeout=5) as connection:
        return holds_documents(connection)


def choose_language(connection: Connection[Row], language: str) -> None:
    """The language picked when setting up; a library taken over with documents keeps its own."""
    if holds_documents(connection):
        return
    connection.execute(
        """
        INSERT INTO settings (language) VALUES (%s)
        ON CONFLICT (tenant_id) DO UPDATE SET language = EXCLUDED.language, updated_at = now()
        """,
        (language,),
    )


def save_profile(pool: TenantPool, language: str, profile: str) -> None:
    with pool.connection(timeout=5) as connection, connection.transaction():
        current = connection.execute("SELECT language FROM settings FOR UPDATE").fetchone()
        changes = language != (current["language"] if current else DEFAULT_LANGUAGE)
        if changes and holds_documents(connection):
            raise LanguageLocked("The language is fixed once the library holds documents")
        connection.execute(
            """
            INSERT INTO settings (language, profile) VALUES (%s, btrim(%s))
            ON CONFLICT (tenant_id) DO UPDATE SET
                language = EXCLUDED.language, profile = EXCLUDED.profile, updated_at = now()
            """,
            (language, profile),
        )
