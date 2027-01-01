import asyncio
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
from paperlark.db import tenancy
from paperlark.db.migrations import migrate, schema_is_current
from paperlark.db.pool import create_pool
from paperlark.db.tenancy import TenantPool
from paperlark.jobs.handlers import JobHandlers
from paperlark.jobs.kinds import PROCESS_UPLOAD
from paperlark.jobs.queue import JobQueue, enqueue_coalesced
from paperlark.main import app
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.intake import UploadRequest, store_upload
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.store import PipelineStore
from paperlark.pipeline.types import UploadTarget
from paperlark.worker import process_job


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    if os.environ.get("PAPERLARK_TEST_DATABASE") != "1":
        pytest.fail("Tests require an isolated database and PAPERLARK_TEST_DATABASE=1")
    with TestClient(app):
        pass


@pytest.fixture
def raw_pool():
    connection_pool = create_pool(Settings.from_env())
    connection_pool.open(wait=True, timeout=10)
    try:
        yield connection_pool
    finally:
        connection_pool.close()


@pytest.fixture
def pool(raw_pool, tmp_path):
    """Bound to the test tenant."""
    tenant_pool = TenantPool(raw_pool, tenancy.ensure(raw_pool, "test", tmp_path))
    with tenant_pool.connection() as conn:
        conn.execute("DELETE FROM jobs")
    try:
        yield tenant_pool
    finally:
        with tenant_pool.connection() as conn:
            conn.execute("DELETE FROM jobs")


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
    assert schema_is_current(pool.pool)
    # Only the owner of the tables, which runs migrations, may change the version.
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as owner:
        current = owner.execute("SELECT version_num FROM alembic_version").fetchone()
        owner.execute("UPDATE alembic_version SET version_num = 'outdated'")
        try:
            assert not schema_is_current(pool.pool)
        finally:
            owner.execute("UPDATE alembic_version SET version_num = %s", current)


def test_schema_enforces_facts_document_and_page_invariants(pool):
    content_id, document_id, run_id = uuid4(), uuid4(), uuid4()
    parent_id, child_id = uuid4(), uuid4()
    with pool.connection() as conn:
        conn.execute("DELETE FROM uploads")
        conn.execute("DELETE FROM folders")
        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM contents")
        conn.execute(
            "INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path) "
            "VALUES (%s, %s, 1, 'text', 'text/plain', 'archive/aa/a.original.txt')",
            (content_id, "a" * 64),
        )
        conn.execute(
            "INSERT INTO uploads (id, original_filename, size_bytes, library, content_id) "
            "VALUES (%s, 'a.txt', 1, 'documents', %s)",
            (run_id, content_id),
        )
        conn.execute("INSERT INTO analyses (id, library) VALUES (%s, 'documents')", (run_id,))
        conn.execute(
            "INSERT INTO analysis_pages (analysis_id, page, text, description, source, model) "
            "VALUES (%s, 1, 'Rechnung Telekom', 'Logo', 'vision', 'test-model')",
            (run_id,),
        )
        found = conn.execute(
            "SELECT page FROM analysis_pages WHERE search @@ plainto_tsquery('simple', 'telekom logo')"
        ).fetchall()
        assert [row["page"] for row in found] == [1]
        conn.execute(
            "INSERT INTO analysis_attributes (analysis_id, key, value, value_number) "
            "VALUES (%s, 'gross_amount', '12.50', 12.50)",
            (run_id,),
        )
        conn.execute(
            "INSERT INTO analysis_attributes (analysis_id, key, value) VALUES (%s, 'document_number', '4711')",
            (run_id,),
        )
        conn.execute(
            "INSERT INTO documents (id, content_id, library, filename, analysis_id) "
            "VALUES (%s, %s, 'documents', 'Rechnung.pdf', %s)",
            (document_id, content_id, run_id),
        )
        conn.execute("INSERT INTO folders (id, library, name) VALUES (%s, 'documents', 'Auto')", (parent_id,))
        conn.execute(
            "INSERT INTO folders (id, library, parent_id, name) VALUES (%s, 'documents', %s, 'Versicherung')",
            (child_id, parent_id),
        )
        conn.execute("UPDATE documents SET folder_id = %s WHERE id = %s", (parent_id, document_id))
        conn.execute("INSERT INTO analysis_tags (analysis_id, tag) VALUES (%s, 'Telefon')", (run_id,))
        keys = {
            row["key"] for row in conn.execute("SELECT key FROM attribute_keys WHERE builtin").fetchall()
        }
        assert keys == {
            "document_type", "document_date", "gross_amount", "currency", "document_number",
            "reference", "account_number", "item_id", "subject", "summary", "project", "event",
            "partner", "person", "item", "location", "net_amount", "tax_amount", "period_start",
            "period_end", "due_date", "valid_from", "valid_until", "cancellation_deadline",
            "tax_year",
        }

    invalid = [
        *[
            ("INSERT INTO folders (id, library, name) VALUES (%s, 'documents', %s)", (uuid4(), name))
            for name in ["", "a/b", " Auto", "..", "AUTO"]
        ],
        ("UPDATE folders SET parent_id = %s WHERE id = %s", (child_id, parent_id)),
        # Names are unique in their place.
        (
            "INSERT INTO documents (id, content_id, library, filename, folder_id) "
            "VALUES (%s, %s, 'documents', 'RECHNUNG.pdf', %s)",
            (uuid4(), content_id, parent_id),
        ),
        ("UPDATE documents SET placed_by = 'someone' WHERE id = %s", (document_id,)),
        (
            "INSERT INTO documents (id, content_id, library, filename) "
            "VALUES (%s, %s, 'photos', 'x.jpg')",
            (uuid4(), content_id),
        ),
        (
            "INSERT INTO analysis_attributes (analysis_id, key, value) VALUES (%s, 'unknown_key', 'x')",
            (run_id,),
        ),
        ("UPDATE analyses SET library = 'photos', proposed_filename = 'x.jpg' WHERE id = %s", (run_id,)),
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
            "INSERT INTO analysis_pages (analysis_id, page, text, source) VALUES (%s, 2, 'x', 'vision')",
            (run_id,),
        ),
        (
            "INSERT INTO uploads (id, original_filename, size_bytes, library, expected_revision) "
            "VALUES (%s, 'a.pdf', 1, 'documents', 2)",
            (uuid4(),),
        ),
        (
            "INSERT INTO uploads (id, origin, original_filename, size_bytes, library) "
            "VALUES (%s, 'move', 'a.pdf', 1, 'documents')",
            (uuid4(),),
        ),
        ("INSERT INTO settings (language) VALUES ('fr')", ()),
    ]
    for statement, params in invalid:
        with pytest.raises(psycopg.errors.IntegrityError):
            with pool.connection() as conn:
                conn.execute(statement, params)

    with pool.connection() as conn:
        conn.execute("DELETE FROM folders")
        conn.execute("DELETE FROM uploads")
        conn.execute("DELETE FROM documents")
        conn.execute("DELETE FROM contents")


def test_tenants_see_and_reference_only_their_own_rows(raw_pool, tmp_path):
    first = TenantPool(raw_pool, tenancy.ensure(raw_pool, "tenant-one", tmp_path))
    second = TenantPool(raw_pool, tenancy.ensure(raw_pool, "tenant-two", tmp_path, "Family Two"))
    assert tenancy.ensure(raw_pool, "tenant-one", tmp_path) == first.tenant_id
    assert tenancy.data_dir(tmp_path, second.tenant_id).is_dir()
    with pytest.raises(ValueError):
        tenancy.ensure(raw_pool, "Not A Slug", tmp_path)
    folder_id, job_id = uuid4(), uuid4()
    try:
        for tenant in (first, second):
            with tenant.connection() as conn:
                # The same bytes are archived separately for each tenant.
                conn.execute(
                    "INSERT INTO contents (id, sha256, size_bytes, format, mime_type, archive_path) "
                    "VALUES (%s, %s, 1, 'text', 'text/plain', 'archive/bb/b.original.txt')",
                    (uuid4(), "b" * 64),
                )
                assert conn.execute(
                    "SELECT count(*) AS n FROM attribute_keys WHERE builtin"
                ).fetchone()["n"] == 25
        with first.connection() as conn:
            conn.execute("INSERT INTO folders (id, library, name) VALUES (%s, 'documents', 'Auto')", (folder_id,))
            conn.execute("INSERT INTO settings (language) VALUES ('en')")
            JobQueue(first, 30).enqueue("test.job", {}, job_id=job_id, connection=conn)
        with second.connection() as conn:
            assert conn.execute("SELECT id FROM folders WHERE id = %s", (folder_id,)).fetchone() is None
            assert conn.execute("SELECT * FROM settings").fetchall() == []
            assert conn.execute("SELECT id FROM jobs WHERE id = %s", (job_id,)).fetchone() is None
            assert conn.execute("UPDATE folders SET name = 'Taken'").rowcount == 0
            assert len(conn.execute("SELECT id FROM contents").fetchall()) == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with second.connection() as conn:
                conn.execute(
                    "INSERT INTO folders (tenant_id, library, id, name) VALUES (%s, 'documents', %s, 'X')",
                    (first.tenant_id, uuid4()),
                )
        # Foreign key checks see every row, so references carry the tenant.
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with second.connection() as conn:
                conn.execute(
                    "INSERT INTO folders (id, library, parent_id, name) VALUES (%s, 'documents', %s, 'Y')",
                    (uuid4(), folder_id),
                )
        with raw_pool.connection() as conn:
            assert conn.execute("SELECT id FROM folders").fetchall() == []
            # The worker claims jobs of every tenant, but cannot create one without a tenant.
            assert conn.execute("SELECT tenant_id FROM jobs WHERE id = %s", (job_id,)).fetchone() == {
                "tenant_id": first.tenant_id,
            }
            with pytest.raises(psycopg.errors.NotNullViolation):
                enqueue_coalesced(conn, "test.coalesced", uuid4(), 0)
    finally:
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as owner:
            owner.execute("DELETE FROM tenants WHERE slug IN ('tenant-one', 'tenant-two')")


def test_only_one_worker_claims_a_job(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("test.job", {"message": "hello"})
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
    job_id = queue.enqueue("test.job", {"message": "hello"})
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
    job_id = queue.enqueue("test.job", {}, max_attempts=2)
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


def test_coalesced_job_runs_once_more_for_requests_while_running(pool):
    queue = JobQueue(pool, 30)
    job_id = uuid4()

    def request():
        with pool.connection() as conn:
            enqueue_coalesced(conn, "test.coalesced", job_id, 0)

    def expire_lease():
        with pool.connection() as conn:
            conn.execute(
                "UPDATE jobs SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
                (job_id,),
            )

    request()
    request()
    job = queue.claim()
    assert job is not None and job.id == job_id
    assert queue.claim() is None
    request()
    assert job_row(pool, job_id)["rerun"]
    assert queue.complete(job, {})
    assert (job_row(pool, job_id)["status"], job_row(pool, job_id)["rerun"]) == ("queued", False)
    job = queue.claim()
    assert job is not None and queue.complete(job, {})
    assert job_row(pool, job_id)["status"] == "succeeded"
    # A finished job is queued again; one lost in its last attempt keeps a pending request.
    request()
    with pool.connection() as conn:
        conn.execute("UPDATE jobs SET max_attempts = 1 WHERE id = %s", (job_id,))
    job = queue.claim()
    assert job is not None
    request()
    expire_lease()
    # Recovering the lost run queues it anew, so the same claim starts it again.
    job = queue.claim()
    assert job is not None and job.attempts == 1
    assert queue.fail(job, "broken", retry=False)
    assert job_row(pool, job_id)["status"] == "failed"
    request()
    assert (job_row(pool, job_id)["status"], job_row(pool, job_id)["last_error"]) == ("queued", None)


def test_configured_max_attempts_applies_to_new_jobs(pool, monkeypatch):
    monkeypatch.setenv("WORKER_MAX_ATTEMPTS", "1")
    settings = Settings.from_env()
    queue = JobQueue(pool, 30, settings.worker_max_attempts)
    job_id = queue.enqueue("test.job", {})
    job = queue.claim()
    assert job is not None and job.max_attempts == 1
    assert queue.fail(job, "failure")
    assert job_row(pool, job_id)["status"] == "failed"

    monkeypatch.setenv("WORKER_MAX_ATTEMPTS", "0")
    with pytest.raises(ValidationError):
        Settings.from_env()


def test_long_job_renews_its_lease(pool, monkeypatch):
    queue = JobQueue(pool, 3)
    job_id = queue.enqueue("test.job", {})
    job = queue.claim()
    assert job is not None

    def slow_handler(job, fence):
        time.sleep(4)
        return {"finished": True}

    process_job(queue, job, slow_handler)
    row = job_row(pool, job_id)
    assert row["status"] == "succeeded"
    assert row["result"] == {"finished": True}


def test_permanent_handler_failure_is_not_retried(pool):
    queue = JobQueue(pool, 30)
    job_id = queue.enqueue("unknown", {}, max_attempts=3)
    job = queue.claim()
    assert job is not None
    process_job(queue, job, JobHandlers(Runner(pool, Settings.from_env())))
    row = job_row(pool, job_id)
    assert (row["status"], row["attempts"]) == ("failed", 1)
    assert "Unknown job kind" in row["last_error"]


def test_worker_discards_result_after_losing_lease(pool, monkeypatch):
    queue = JobQueue(pool, 3)
    job_id = queue.enqueue("test.job", {})
    job = queue.claim()
    assert job is not None

    def slow_handler(job, fence):
        time.sleep(1.5)
        return {"stale": True}

    monkeypatch.setattr(queue, "renew", lambda job: False)
    process_job(queue, job, slow_handler)
    row = job_row(pool, job_id)
    assert row["status"] == "running"
    assert row["result"] is None


def test_worker_process_handles_a_queued_upload(pool, tmp_path):
    queue = JobQueue(pool, 30)
    store = PipelineStore(pool)

    async def chunks():
        yield b"7z\xbc\xaf\x27\x1c"

    def enqueue(connection, upload):
        queue.enqueue(
            PROCESS_UPLOAD, {"upload_id": str(upload.id)}, job_id=upload.id, connection=connection,
        )

    upload = asyncio.run(store_upload(
        Incoming(tenancy.data_dir(tmp_path, pool.tenant_id)), store, UploadRequest("archive.7z", UploadTarget(library="photos")),
        chunks(), 1024, on_create=enqueue,
    ))
    env = os.environ | {"WORKER_POLL_SECONDS": "0.1", "DATA_DIR": str(tmp_path)}
    worker = subprocess.Popen([sys.executable, "-m", "paperlark.worker"], env=env)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            row = job_row(pool, upload.id)
            if row["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.1)
        assert row["status"] == "succeeded"
        assert row["result"] == {"upload_id": str(upload.id), "state": "failed"}
        failed = tenancy.data_dir(tmp_path, pool.tenant_id) / "failed" / "uploads"
        assert (failed / str(upload.id) / "source").is_file()
    finally:
        worker.terminate()
        worker.wait(timeout=10)
        with pool.connection() as conn:
            conn.execute("DELETE FROM uploads WHERE id = %s", (upload.id,))


def test_higher_priority_jobs_are_claimed_first(pool):
    queue = JobQueue(pool, 30)
    low = queue.enqueue("test.low", {})
    high = queue.enqueue("test.high", {}, priority=10)
    assert queue.waiting_above(0)
    assert not queue.waiting_above(10)
    claimed = queue.claim()
    assert claimed is not None and (claimed.id, claimed.priority) == (high, 10)
    assert not queue.waiting_above(0)
    claimed = queue.claim()
    assert claimed is not None and claimed.id == low
