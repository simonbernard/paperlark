import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Each tenant's archive, incoming, and failed files.
DATA_DIRECTORIES = ("tenants",)

# The whole schema goes; the API recreates it from the migration when it next starts.
RESET_SQL = """
SET lock_timeout = '5s';
SET statement_timeout = '30s';
DROP SCHEMA public CASCADE;
CREATE SCHEMA public;
"""
# They use the database and the files, so they must be stopped; the database itself is started
# for the reset if it isn't running.
SERVICES = ("app", "worker")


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
    services = running_services()
    if services:
        raise ValueError(
            f"{' and '.join(services)} still running; stop them first: docker compose stop {' '.join(services)}"
        )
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


def running(service: str) -> bool:
    return bool(compose("ps", "--quiet", "--status", "running", service).strip())


def running_services() -> list[str]:
    return [service for service in SERVICES if running(service)]


def main() -> int:
    try:
        data = check_preconditions()
        print(
            "WARNING: This permanently deletes the database schema with all its data "
            "and all files in:"
        )
        for name in DATA_DIRECTORIES:
            print(f"  {data / name}")
        print("Originals are included. .env and the model volume are retained.")
        print("The app recreates the schema when it next starts.")
        if input("Type RESET to continue: ") != "RESET":
            print("Reset cancelled.")
            return 1
        data = check_preconditions()
        # Only the database is needed; it is left as it was found.
        started = not running("db")
        if started:
            print("Starting the database...")
            compose("up", "--detach", "--wait", "db")
        try:
            compose(
                "exec", "-T", "db", "sh", "-c",
                'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                input_text=RESET_SQL,
            )
            print("Database schema removed. Clearing files...")
            clear_files(data)
        finally:
            if started:
                compose("stop", "db")
        print("Reset complete. Start the app to recreate the schema.")
        return 0
    except (OSError, EOFError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Reset failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
