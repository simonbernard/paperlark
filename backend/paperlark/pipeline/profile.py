"""The owner's filing settings: file name language and a description used in prompts."""

from __future__ import annotations

from typing import Any

from paperlark.db.tenancy import TenantPool


def load_profile(pool: TenantPool) -> dict[str, Any] | None:
    with pool.connection(timeout=5) as connection:
        return connection.execute("SELECT language, profile, updated_at FROM settings").fetchone()


def save_profile(pool: TenantPool, language: str, profile: str) -> None:
    with pool.connection(timeout=5) as connection:
        connection.execute(
            """
            INSERT INTO settings (language, profile) VALUES (%s, btrim(%s))
            ON CONFLICT (tenant_id) DO UPDATE SET
                language = EXCLUDED.language, profile = EXCLUDED.profile, updated_at = now()
            """,
            (language, profile),
        )
