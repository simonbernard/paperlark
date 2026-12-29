"""Tenants: separate libraries in one installation, e.g. one per family.

Row-level security limits every connection to the tenant it is bound to
(`paperlark.tenant_id`); tenant-owned rows get that tenant's ID by default, and
a connection bound to no tenant sees no tenant data. The pool's connections
act as `APP_ROLE`, which row-level security applies to, unlike the owner of
the tables. Each tenant also has its own data directory.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg_pool import ConnectionPool

from paperlark.core.storage import sync_directory

Row = dict[str, Any]
# Must match APP_ROLE in migrations/versions/0001_initial.py.
APP_ROLE = "paperlark_app"
SETTING = "paperlark.tenant_id"
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


def configure(connection: Connection[Row]) -> None:
    """Act as the application role for the connection's lifetime."""
    connection.execute(f"SET ROLE {APP_ROLE}")
    connection.commit()


def reset(connection: Connection[Row]) -> None:
    """Unbind a connection returned to the pool."""
    connection.execute(f"RESET {SETTING}")
    connection.commit()


def bind(connection: Connection[Row], tenant_id: UUID) -> None:
    """Bind the connection to a tenant; committed, so callers still start their own transactions."""
    connection.execute("SELECT set_config(%s, %s, false)", (SETTING, str(tenant_id)))
    connection.commit()


class TenantPool:
    """The pool as one tenant sees it: each connection is bound to the tenant."""

    def __init__(self, pool: ConnectionPool, tenant_id: UUID) -> None:
        self.pool = pool
        self.tenant_id = tenant_id

    @contextmanager
    def connection(self, timeout: float | None = None) -> Iterator[Connection[Row]]:
        with self.pool.connection(timeout=timeout) as connection:
            bind(connection, self.tenant_id)
            yield connection


def data_dir(root: Path, tenant_id: UUID) -> Path:
    """The tenant's own archive, incoming, and failed files."""
    return root / "tenants" / str(tenant_id)


def ensure(pool: ConnectionPool, slug: str, data_root: Path, name: str | None = None) -> UUID:
    """The tenant with this slug, created with its data directory if it does not exist."""
    if SLUG.fullmatch(slug) is None:
        raise ValueError("A tenant slug consists of lowercase letters, digits, and hyphens")
    with pool.connection(timeout=5) as connection:
        row = connection.execute(
            """
            INSERT INTO tenants (id, slug, name) VALUES (%s, %s, %s)
            ON CONFLICT (slug) DO NOTHING RETURNING id
            """,
            (uuid4(), slug, (name or slug).strip()),
        ).fetchone() or connection.execute(
            "SELECT id FROM tenants WHERE slug = %s", (slug,),
        ).fetchone()
    assert row is not None
    create_data_dir(data_root, row["id"])
    return row["id"]


def create_data_dir(root: Path, tenant_id: UUID) -> None:
    directory = data_dir(root, tenant_id)
    if not directory.exists():
        directory.mkdir(parents=True, exist_ok=True)
        sync_directory(directory.parent)
        sync_directory(directory.parent.parent)


def all_tenants(pool: ConnectionPool) -> list[Row]:
    with pool.connection(timeout=5) as connection:
        return connection.execute(
            "SELECT id, slug, name, created_at FROM tenants ORDER BY slug"
        ).fetchall()
