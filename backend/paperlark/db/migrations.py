from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg_pool import ConnectionPool

_migration_lock = Lock()


def migration_config() -> Config:
    return Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))


def migrate() -> None:
    with _migration_lock:
        command.upgrade(migration_config(), "head")


def schema_is_current(pool: ConnectionPool) -> bool:
    expected = set(ScriptDirectory.from_config(migration_config()).get_heads())
    with pool.connection() as conn:
        exists = conn.execute(
            "SELECT to_regclass('alembic_version') AS version_table"
        ).fetchone()
        if exists is None or exists["version_table"] is None:
            return False
        rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    return {row["version_num"] for row in rows} == expected
