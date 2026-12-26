"""The owner's filing settings: file name language and a description used in prompts."""

from __future__ import annotations

from typing import Any

from psycopg_pool import ConnectionPool


def load_profile(pool: ConnectionPool) -> dict[str, Any] | None:
    with pool.connection(timeout=5) as connection:
        return connection.execute("SELECT language, profile, updated_at FROM settings").fetchone()


def save_profile(pool: ConnectionPool, language: str, profile: str) -> None:
    with pool.connection(timeout=5) as connection:
        connection.execute(
            """
            INSERT INTO settings (language, profile) VALUES (%s, btrim(%s))
            ON CONFLICT (id) DO UPDATE SET
                language = EXCLUDED.language, profile = EXCLUDED.profile, updated_at = now()
            """,
            (language, profile),
        )
