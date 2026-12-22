import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from paperlark.core.config import Settings
from paperlark.db.migrations import migrate, schema_is_current
from paperlark.db.pool import create_pool
from paperlark.jobs.queue import JobQueue
from paperlark.main import app
from paperlark.worker import process_job


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    if os.environ.get("PAPERLARK_TEST_DATABASE") != "1":
        pytest.fail("Tests require an isolated database and PAPERLARK_TEST_DATABASE=1")
    with TestClient(app):
        pass


@pytest.fixture
def pool():
    connection_pool = create_pool(Settings.from_env())
    connection_pool.open(wait=True, timeout=10)
    with connection_pool.connection() as conn:
        conn.execute("DELETE FROM jobs")
    try:
        yield connection_pool
    finally:
        with connection_pool.connection() as conn:
            conn.execute("DELETE FROM jobs")
        connection_pool.close()


def job_row(pool, job_id: UUID):
    with pool.connection() as conn:
        return conn.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()


def test_health_and_database_readiness(pool):
    class UnavailablePool:
        def connection(self, timeout):
            raise PoolTimeout("database unavailable")

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/ready").json() == {"status": "ready"}
        app.state.pool = UnavailablePool()
        assert client.get("/api/ready").status_code == 503


def test_jobs_endpoint_paginates_and_exposes_job_details(pool):
    queue = JobQueue(pool, 30)
    ids = {str(queue.enqueue("system.echo", {"message": str(i)})) for i in range(3)}
    with TestClient(app) as client:
        first = client.get("/api/jobs?limit=2").json()
        second = client.get("/api/jobs?limit=2&offset=2").json()
        assert first["has_more"] is True
        assert second["has_more"] is False
        assert {job["id"] for job in first["items"] + second["items"]} == ids
        assert first["items"][0]["payload"]["message"] in {"0", "1", "2"}
        assert "lease_token" not in first["items"][0]
        assert client.get("/api/jobs?limit=101").status_code == 422


def test_schema_version_and_concurrent_migrations(pool):
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(lambda _: migrate(), range(2)))
        list(
            executor.map(
                lambda _: subprocess.run(
                    [sys.executable, "-c", "from paperlark.db.migrations import migrate; migrate()"],
                    check=True,
                ),
                range(2),
            )
        )
    assert schema_is_current(pool)
    with pool.connection() as conn:
        current = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        conn.execute("UPDATE alembic_version SET version_num = 'outdated'")
    try:
        assert not schema_is_current(pool)
    finally:
        with pool.connection() as conn:
            conn.execute("UPDATE alembic_version SET version_num = %s", (current["version_num"],))


def test_schema_enforces_facts_document_and_page_invariants(pool):
    content_id, partner_id = uuid4(), uuid4()
    with pool.connection() as conn:
        conn.execute("DELETE FROM uploads")
        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM contents")
        conn.execute("DELETE FROM partners")
        conn.execute(
            "INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path) "
            "VALUES (%s, %s, 1, 'text', 'text/plain', 'archive/aa/a.original.txt')",
            (content_id, "a" * 64),
        )
        conn.execute("INSERT INTO partners (id, name) VALUES (%s, 'Telekom')", (partner_id,))
        conn.execute(
            "INSERT INTO content_pages (content_id, page, text, description, source, model) "
            "VALUES (%s, 1, 'Rechnung Telekom', 'Logo', 'vision', 'test-model')",
            (content_id,),
        )
        found = conn.execute(
            "SELECT page FROM content_pages WHERE search @@ plainto_tsquery('simple', 'telekom logo')"
        ).fetchall()
        assert [row["page"] for row in found] == [1]
        conn.execute(
            "INSERT INTO content_attributes (content_id, key, value, value_number) "
            "VALUES (%s, 'amount', '12.50', 12.50)",
            (content_id,),
        )
        conn.execute(
            "INSERT INTO content_attributes (content_id, key, value) VALUES (%s, 'document_number', '4711')",
            (content_id,),
        )
        conn.execute("UPDATE contents SET partner_id = %s WHERE id = %s", (partner_id, content_id))
        conn.execute(
            "INSERT INTO documents (id, content_id, kind, folder, filename) "
            "VALUES (%s, %s, 'document', 'Telekom/2024', 'Rechnung.pdf')",
            (uuid4(), content_id),
        )
        conn.execute("INSERT INTO content_tags (content_id, tag) VALUES (%s, 'Telefon')", (content_id,))
        keys = {
            row["key"] for row in conn.execute("SELECT key FROM attribute_keys WHERE builtin").fetchall()
        }
        assert keys == {
            "document_type", "document_date", "amount", "currency", "document_number",
            "reference", "account_number", "item_id", "subject", "summary", "project", "event",
            "person", "item", "location", "net_amount", "tax_amount", "period_start",
            "period_end", "due_date", "valid_from", "valid_until", "cancellation_deadline",
            "tax_year",
        }

    invalid = [
        ("INSERT INTO partners (id, name) VALUES (%s, 'TELEKOM')", (uuid4(),)),
        ("INSERT INTO partners (id, name) VALUES (%s, 'a/b')", (uuid4(),)),
        (
            "INSERT INTO documents (id, content_id, kind, folder, filename) "
            "VALUES (%s, %s, 'document', 'telekom/2024', 'RECHNUNG.pdf')",
            (uuid4(), content_id),
        ),
        *[
            ("UPDATE documents SET folder = %s WHERE content_id = %s", (folder, content_id))
            for folder in ["", "/Telekom", "Telekom/", "Telekom//2024", "Telekom/../x", " Telekom/2024"]
        ],
        ("UPDATE content_attributes SET source = 'guess' WHERE content_id = %s", (content_id,)),
        (
            "INSERT INTO content_attributes (content_id, key, value) VALUES (%s, 'unknown_key', 'x')",
            (content_id,),
        ),
        (
            "INSERT INTO attribute_keys (key, value_type, description, labels) "
            "VALUES ('Bad Key', 'text', 'x', %s)",
            (Jsonb({"de": "x", "en": "x"}),),
        ),
        (
            "INSERT INTO attribute_keys (key, value_type, description, labels) "
            "VALUES ('only_german', 'text', 'x', %s)",
            (Jsonb({"de": "x"}),),
        ),
        (
            "INSERT INTO content_pages (content_id, page, text, source) VALUES (%s, 2, 'x', 'vision')",
            (content_id,),
        ),
        (
            "INSERT INTO uploads (id, original_filename, size_bytes, expected_revision) "
            "VALUES (%s, 'a.pdf', 1, 2)",
            (uuid4(),),
        ),
        ("INSERT INTO settings (language) VALUES ('fr')", ()),
    ]
    for statement, params in invalid:
        with pytest.raises(psycopg.errors.IntegrityError):
            with pool.connection() as conn:
                conn.execute(statement, params)

    with pool.connection() as conn:
        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM contents")
        conn.execute("DELETE FROM partners")


def test_only_one_worker_claims_a_job(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("system.echo", {"message": "hello"})
    barrier = threading.Barrier(2)

    def claim():
        barrier.wait(timeout=5)
        return queue.claim()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: claim(), range(2)))
    claimed = [job for job in results if job is not None]
    assert len(claimed) == 1
    assert claimed[0].id == job_id


def test_expired_lease_is_reclaimed_and_old_worker_is_fenced(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("system.echo", {"message": "hello"})
    original = queue.claim()
    assert original is not None
    with pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
            (job_id,),
        )
    replacement = queue.claim()
    assert replacement is not None and replacement.attempts == 2
    assert not queue.renew(original)
    assert not queue.complete(original, {"message": "stale"})
    assert queue.complete(replacement, {"message": "hello"})
    assert job_row(pool, job_id)["result"] == {"message": "hello"}


def test_failures_retry_and_expired_last_attempt_is_failed(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("system.echo", {}, max_attempts=2)
    first = queue.claim()
    assert first is not None and queue.fail(first, "temporary failure")
    assert job_row(pool, job_id)["status"] == "queued"
    assert queue.claim() is None
    with pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET available_at = now() - interval '1 second' WHERE id = %s",
            (job_id,),
        )
    second = queue.claim()
    assert second is not None and second.attempts == 2
    with pool.connection() as conn:
        conn.execute(
            "UPDATE jobs SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
            (job_id,),
        )
    assert queue.claim() is None
    assert job_row(pool, job_id)["status"] == "failed"


def test_configured_max_attempts_applies_to_new_jobs(pool, monkeypatch):
    monkeypatch.setenv("WORKER_MAX_ATTEMPTS", "1")
    settings = Settings.from_env()
    queue = JobQueue(pool, 30, settings.worker_max_attempts)
    job_id = queue.enqueue("system.echo", {})
    job = queue.claim()
    assert job is not None and job.max_attempts == 1
    assert queue.fail(job, "failure")
    assert job_row(pool, job_id)["status"] == "failed"

    monkeypatch.setenv("WORKER_MAX_ATTEMPTS", "0")
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_long_job_renews_its_lease(pool, monkeypatch):
    queue = JobQueue(pool, 3)
    job_id = queue.enqueue("system.echo", {})
    job = queue.claim()
    assert job is not None

    def slow_handler(kind, payload):
        time.sleep(4)
        return {"finished": True}

    monkeypatch.setattr("paperlark.worker.handle_job", slow_handler)
    process_job(queue, job)
    row = job_row(pool, job_id)
    assert row["status"] == "succeeded"
    assert row["result"] == {"finished": True}


def test_worker_records_handler_failure(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("unknown", {}, max_attempts=1)
    job = queue.claim()
    assert job is not None
    process_job(queue, job)
    row = job_row(pool, job_id)
    assert row["status"] == "failed"
    assert "Unknown job kind" in row["last_error"]


def test_worker_discards_result_after_losing_lease(pool, monkeypatch):
    queue = JobQueue(pool, 3)
    job_id = queue.enqueue("system.echo", {})
    job = queue.claim()
    assert job is not None

    def slow_handler(kind, payload):
        time.sleep(1.5)
        return {"stale": True}

    monkeypatch.setattr("paperlark.worker.handle_job", slow_handler)
    monkeypatch.setattr(queue, "renew", lambda job: False)
    process_job(queue, job)
    row = job_row(pool, job_id)
    assert row["status"] == "running"
    assert row["result"] is None


def test_worker_process_handles_internal_job(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("system.echo", {"message": "worker test"})
    env = os.environ | {"WORKER_POLL_SECONDS": "0.1"}
    worker = subprocess.Popen([sys.executable, "-m", "paperlark.worker"], env=env)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            row = job_row(pool, job_id)
            if row["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.1)
        assert row["status"] == "succeeded"
        assert row["result"] == {"message": "worker test"}
    finally:
        worker.terminate()
        worker.wait(timeout=10)
