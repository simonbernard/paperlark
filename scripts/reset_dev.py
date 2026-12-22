import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIRECTORIES = ("archive", "failed", "uploads")

RESET_SQL = """
SET lock_timeout = '5s';
SET statement_timeout = '30s';
DO $$
DECLARE
    table_names text;
BEGIN
    SELECT string_agg(format('%I.%I', n.nspname, c.relname), ', ' ORDER BY c.relname)
    INTO table_names
    FROM pg_class AS c
    JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
        AND c.relkind IN ('r', 'p')
        AND c.relname NOT IN ('alembic_version', 'attribute_keys')
        AND NOT EXISTS (
            SELECT 1 FROM pg_depend AS d
            WHERE d.classid = 'pg_class'::regclass
                AND d.objid = c.oid
                AND d.refclassid = 'pg_extension'::regclass
                AND d.deptype = 'e'
        );
    IF table_names IS NOT NULL THEN
        EXECUTE 'TRUNCATE TABLE ' || table_names || ' RESTART IDENTITY';
    END IF;
END $$;
"""


def compose(*args: str, input_text: str = "") -> str:
    result = subprocess.run(
        ["docker", "compose", *args],
        cwd=PROJECT_ROOT,
        input=input_text,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        raise RuntimeError(f"Docker Compose {args[0]} failed: {detail}")
    return result.stdout


def check_preconditions() -> Path:
    data = PROJECT_ROOT / "data"
    if data.is_symlink() or (data.exists() and not data.is_dir()):
        raise ValueError("The repository data directory must be a real directory, not a symlink")
    for name in DATA_DIRECTORIES:
        path = data / name
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(f"{path} must be a real directory, not a symlink")

    config = json.loads(compose("config", "--format", "json"))
    for service in ("app", "worker"):
        mounts = [
            mount for mount in config["services"][service].get("volumes", [])
            if mount.get("target") == "/data"
        ]
        if (
            len(mounts) != 1
            or mounts[0].get("type") != "bind"
            or not isinstance(mounts[0].get("source"), str)
            or Path(mounts[0]["source"]).resolve() != data.resolve()
        ):
            raise ValueError(f"{service} must use the repository's ./data directory")
    if not compose("ps", "--all", "--quiet", "--status", "running", "db").strip():
        raise ValueError("The Compose database must be running")
    return data


def clear_files(data: Path) -> None:
    if data.is_symlink():
        raise ValueError(f"{data} must not be a symlink")
    for name in DATA_DIRECTORIES:
        directory = data / name
        if directory.is_symlink():
            raise ValueError(f"{directory} must not be a symlink")
        if not directory.exists():
            continue
        for entry in directory.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                entry.unlink()
            else:
                shutil.rmtree(entry)


def main() -> int:
    try:
        data = check_preconditions()
        print(
            "WARNING: This permanently deletes all rows in public database tables "
            "except alembic_version, the attribute key vocabulary, and "
            "extension-owned tables, and all files in:"
        )
        for name in DATA_DIRECTORIES:
            print(f"  {data / name}")
        print("Originals are included. The database schema, .env and model volume are retained.")
        print("Running workers may write new data during or after the reset.")
        if input("Type RESET to continue: ") != "RESET":
            print("Reset cancelled.")
            return 1
        data = check_preconditions()
        compose(
            "exec", "-T", "db", "sh", "-c",
            'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
            input_text=RESET_SQL,
        )
        print("Database records removed. Clearing files...")
        clear_files(data)
        print("Reset complete.")
        return 0
    except (OSError, EOFError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Reset failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
