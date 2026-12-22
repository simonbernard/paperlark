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

    def fake_compose(*args, input_text=""):
        calls.append((args, input_text))
        if args[0] == "config":
            return json.dumps(config)
        if args[0] == "ps":
            return "db-container\n"
        if args[0] == "exec":
            return ""
        raise AssertionError(f"Unexpected Compose call: {args}")

    monkeypatch.setattr(reset_dev, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(reset_dev, "compose", fake_compose)
    return data, config, calls


def test_reset_clears_only_selected_local_directories(reset_environment, tmp_path, monkeypatch):
    data, _, calls = reset_environment
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (data / "failed" / "link").symlink_to(outside, target_is_directory=True)
    nested = data / "archive" / "nested"
    nested.mkdir()
    (nested / "original").write_text("image")
    upload = data / "uploads" / str(uuid4())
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


def test_cancelled_reset_does_not_change_data(reset_environment, monkeypatch):
    data, _, calls = reset_environment
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert reset_dev.main() == 1
    assert (data / "failed" / "original.txt").is_file()
    assert all(args[0] != "exec" for args, _ in calls)


@pytest.mark.parametrize("directory_name", ["archive", "uploads"])
def test_reset_rejects_external_mount_and_symlink(
    reset_environment, tmp_path, monkeypatch, directory_name
):
    data, config, calls = reset_environment
    config["services"]["worker"]["volumes"][0]["source"] = str(tmp_path / "elsewhere")
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("Unexpected confirmation"))
    assert reset_dev.main() == 1
    config["services"]["worker"]["volumes"][0]["source"] = str(data)
    (data / directory_name / "original.txt").unlink()
    (data / directory_name).rmdir()
    (data / directory_name).symlink_to(tmp_path, target_is_directory=True)
    assert reset_dev.main() == 1
    assert (data / "failed" / "original.txt").is_file()
    assert all(args[0] != "exec" for args, _ in calls)


def test_database_failure_does_not_delete_files(reset_environment, monkeypatch):
    data, _, _ = reset_environment
    original_compose = reset_dev.compose

    def fail_database(*args, input_text=""):
        if args[0] == "exec":
            raise RuntimeError("database unavailable")
        return original_compose(*args, input_text=input_text)

    monkeypatch.setattr(reset_dev, "compose", fail_database)
    monkeypatch.setattr("builtins.input", lambda prompt: "RESET")
    assert reset_dev.main() == 1
    assert (data / "archive" / "original.txt").is_file()


@pytest.mark.parametrize("directory_name", ["archive", "uploads"])
def test_reset_rechecks_directory_before_removing_files(
    reset_environment, tmp_path, monkeypatch, directory_name
):
    data, _, _ = reset_environment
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


def test_reset_sql_preserves_schema_and_migration_state():
    if os.environ.get("PAPERLARK_TEST_DATABASE") != "1":
        pytest.fail("Tests require an isolated database and PAPERLARK_TEST_DATABASE=1")
    migrate()
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        connection.execute("CREATE TABLE reset_future_test (value integer)")
        connection.execute("INSERT INTO reset_future_test VALUES (1)")
        connection.execute(
            "INSERT INTO jobs (id, kind, payload) VALUES (%s, 'system.echo', '{}')",
            (uuid4(),),
        )
        version_before = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        seeds_before = connection.execute("SELECT count(*) FROM attribute_keys").fetchone()
        connection.execute(reset_dev.RESET_SQL)
        assert connection.execute("SELECT count(*) FROM attribute_keys").fetchone() == seeds_before
        assert seeds_before is not None and seeds_before[0] > 0
        assert connection.execute("SELECT count(*) FROM jobs").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM reset_future_test").fetchone() == (0,)
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == version_before
        connection.execute("DROP TABLE reset_future_test")
