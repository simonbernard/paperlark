import json
import os
from uuid import uuid4

import psycopg
import pytest

from paperlark.db.migrations import migrate
from scripts import reset_dev


@pytest.fixture
def reset_environment(tmp_path, monkeypatch):
    data = tmp_path / "data"
    for name in reset_dev.DATA_DIRECTORIES:
        directory = data / name
        directory.mkdir(parents=True)
        (directory / "original.txt").write_text(name)
    (data / "keep.txt").write_text("keep")
    (tmp_path / ".env").write_text("keep")
    config = {
        "services": {
            service: {"volumes": [{"type": "bind", "source": str(data), "target": "/data"}]}
            for service in ("app", "worker")
        }
    }
    calls = []
    running = {"db"}

    def fake_compose(*args, input_text=""):
        calls.append((args, input_text))
        if args[0] == "config":
            return json.dumps(config)
        if args[0] == "ps":
            return f"{args[-1]}-container\n" if args[-1] in running else ""
        if args[0] == "up":
            running.add(args[-1])
            return ""
        if args[0] == "stop":
            running.difference_update(args[1:])
            return ""
        if args[0] == "exec":
            assert "db" in running
            return ""
        raise AssertionError(f"Unexpected Compose call: {args}")

    monkeypatch.setattr(reset_dev, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(reset_dev, "compose", fake_compose)
    return data, config, calls, running


def test_reset_clears_only_selected_local_directories(reset_environment, tmp_path, monkeypatch):
    data, _, calls, _ = reset_environment
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (data / "tenants" / "link").symlink_to(outside, target_is_directory=True)
    tenant = data / "tenants" / str(uuid4())
    nested = tenant / "archive" / "nested"
    nested.mkdir(parents=True)
    (nested / "original").write_text("image")
    upload = tenant / "uploads" / str(uuid4())
    upload.mkdir(parents=True)
    (upload / "source").write_bytes(b"uploaded original")
    (upload / "receipt.json").write_text("{}")
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    assert reset_dev.main() == 0
    assert all(not list((data / name).iterdir()) for name in reset_dev.DATA_DIRECTORIES)
    assert not upload.exists()
    assert (data / "keep.txt").read_text() == "keep"
    assert (tmp_path / ".env").read_text() == "keep"
    assert (outside / "keep.txt").read_text() == "keep"
    assert [args[0] for args, _ in calls].count("exec") == 1
    assert next(sql for args, sql in calls if args[0] == "exec") == reset_dev.RESET_SQL
    # A database that was running stays running.
    assert all(args[0] not in {"up", "stop"} for args, _ in calls)


def test_reset_starts_a_stopped_database_and_stops_it_again(reset_environment, monkeypatch):
    _, _, calls, running = reset_environment
    running.clear()
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    assert reset_dev.main() == 0
    order = [args for args, _ in calls if args[0] in {"up", "exec", "stop"}]
    assert [args[0] for args in order] == ["up", "exec", "stop"]
    assert order[0] == ("up", "--detach", "--wait", "db") and order[-1] == ("stop", "db")
    assert not running


def test_reset_refuses_while_the_app_runs(reset_environment, monkeypatch):
    data, _, calls, running = reset_environment
    running.add("worker")
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("Unexpected confirmation"))
    assert reset_dev.main() == 1
    assert (data / "tenants" / "original.txt").is_file()
    assert all(args[0] not in {"exec", "up", "stop"} for args, _ in calls)


def test_cancelled_reset_does_not_change_data(reset_environment, monkeypatch):
    data, _, calls, _ = reset_environment
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert reset_dev.main() == 1
    assert (data / "tenants" / "original.txt").is_file()
    assert all(args[0] != "exec" for args, _ in calls)


@pytest.mark.parametrize("directory_name", reset_dev.DATA_DIRECTORIES)
def test_reset_rejects_external_mount_and_symlink(
    reset_environment, tmp_path, monkeypatch, directory_name
):
    data, config, calls, _ = reset_environment
    config["services"]["worker"]["volumes"][0]["source"] = str(tmp_path / "elsewhere")
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("Unexpected confirmation"))
    assert reset_dev.main() == 1
    config["services"]["worker"]["volumes"][0]["source"] = str(data)
    (data / directory_name / "original.txt").unlink()
    (data / directory_name).rmdir()
    (data / directory_name).symlink_to(tmp_path, target_is_directory=True)
    assert reset_dev.main() == 1
    assert (tmp_path / ".env").read_text() == "keep"
    assert all(args[0] != "exec" for args, _ in calls)


def test_database_failure_does_not_delete_files(reset_environment, monkeypatch):
    data, _, calls, running = reset_environment
    running.clear()
    original_compose = reset_dev.compose

    def fail_database(*args, input_text=""):
        if args[0] == "exec":
            raise RuntimeError("database unavailable")
        return original_compose(*args, input_text=input_text)

    monkeypatch.setattr(reset_dev, "compose", fail_database)
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    assert reset_dev.main() == 1
    assert (data / "tenants" / "original.txt").is_file()
    # A database the reset started is stopped again even when the reset fails.
    assert calls[-1][0] == ("stop", "db")


@pytest.mark.parametrize("directory_name", reset_dev.DATA_DIRECTORIES)
def test_reset_rechecks_directory_before_removing_files(
    reset_environment, tmp_path, monkeypatch, directory_name
):
    data, _, _, _ = reset_environment
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    original_compose = reset_dev.compose

    def replace_directory(*args, input_text=""):
        result = original_compose(*args, input_text=input_text)
        if args[0] == "exec":
            (data / directory_name / "original.txt").unlink()
            (data / directory_name).rmdir()
            (data / directory_name).symlink_to(outside, target_is_directory=True)
        return result

    monkeypatch.setattr(reset_dev, "compose", replace_directory)
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    assert reset_dev.main() == 1
    assert (outside / "keep.txt").read_text() == "keep"


def test_reset_sql_drops_the_schema_and_migration_recreates_it():
    if os.environ.get("PAPERLARK_TEST_DATABASE") != "1":
        pytest.fail("Tests require an isolated database and PAPERLARK_TEST_DATABASE=1")
    migrate()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        tenant_id = uuid4()
        connection.execute(
            "INSERT INTO tenants (id, slug, name) VALUES (%s, %s, 'Reset')", (tenant_id, f"reset-{tenant_id}"),
        )
        connection.execute(
            "INSERT INTO jobs (id, tenant_id, kind, payload) VALUES (%s, %s, 'system.echo', '{}')",
            (uuid4(), tenant_id),
        )
        connection.execute(reset_dev.RESET_SQL)
        assert connection.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
        ).fetchone() == (0,)
    migrate()
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        assert connection.execute("SELECT count(*) FROM tenants").fetchone() == (0,)
        seeds = connection.execute("SELECT count(*) FROM builtin_attribute_keys").fetchone()
        assert seeds is not None and seeds[0] > 0
