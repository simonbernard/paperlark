import logging
import signal
import time
from threading import Event, Thread
from types import FrameType
from typing import Any
from uuid import UUID

from psycopg import Error
from psycopg_pool import PoolTimeout

from paperlark.core.config import Settings
from paperlark.core.logging import configure_logging
from paperlark.core.models import OllamaClient
from paperlark.db import tenancy
from paperlark.db.migrations import schema_is_current
from paperlark.db.pool import create_pool
from paperlark.db.tenancy import TenantPool
from paperlark.jobs import library_match, upkeep
from paperlark.jobs.handlers import Handler, JobHandlers, PermanentFailure
from paperlark.jobs.queue import Job, JobQueue
from paperlark.pipeline.runner import Runner

logger = logging.getLogger(__name__)
SWEEP_SECONDS = 600


def process_job(queue: JobQueue, job: Job, handle: Handler) -> None:
    finished = Event()
    lease_lost = Event()

    def heartbeat() -> None:
        while not finished.wait(queue.lease_seconds / 3):
            try:
                if not queue.renew(job):
                    logger.error("Lease lost for job %s", job.id)
                    lease_lost.set()
                    return
            except (Error, PoolTimeout):
                logger.exception("Could not renew lease for job %s", job.id)
                lease_lost.set()
                return

    thread = Thread(target=heartbeat, name=f"job-heartbeat-{job.id}", daemon=True)
    thread.start()
    result: dict[str, Any] | None = None
    failure: Exception | None = None
    try:
        try:
            # Results are stored only while this worker still holds the lease.
            result = handle(job, lambda connection: queue.holds_lease(connection, job))
        except Exception as exc:
            logger.exception("Job %s failed on attempt %s", job.id, job.attempts)
            failure = exc
    finally:
        finished.set()
        thread.join()

    if lease_lost.is_set():
        logger.error("Discarding result for job %s after lease loss", job.id)
    elif failure is not None:
        if not queue.fail(job, str(failure), retry=not isinstance(failure, PermanentFailure)):
            logger.warning("Could not record failure: lease lost for job %s", job.id)
    elif result is None:
        logger.error("Job %s returned no result", job.id)
        if not queue.fail(job, "Job returned no result"):
            logger.warning("Could not record failure: lease lost for job %s", job.id)
    elif not queue.complete(job, result):
        logger.warning("Could not record result: lease lost for job %s", job.id)


def main() -> None:
    configure_logging()
    settings = Settings.from_env()
    stop = Event()

    def shutdown(signum: int, _frame: FrameType | None) -> None:
        logger.info("Received signal %s; stopping worker", signum)
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    pool = create_pool(settings)
    pool.open(wait=True, timeout=10)
    # Claims jobs of every tenant; each job runs bound to its own tenant.
    queue = JobQueue(pool, settings.worker_lease_seconds, settings.worker_max_attempts)
    models = OllamaClient(settings.model_url)

    def runner(tenant_id: UUID) -> Runner:
        return Runner(TenantPool(pool, tenant_id), settings, models)

    try:
        logger.info("Waiting for the current database schema")
        while not stop.is_set():
            try:
                if schema_is_current(pool):
                    break
            except (Error, PoolTimeout):
                logger.exception("Could not check the database schema")
            stop.wait(settings.worker_poll_seconds)
        if stop.is_set():
            return
        # A deployment may change what is stale without any library change.
        try:
            for tenant in tenancy.all_tenants(pool):
                with TenantPool(pool, tenant["id"]).connection() as connection:
                    library_match.request(connection, delay_seconds=0)
        except (Error, PoolTimeout):
            logger.exception("Could not request library matching")
        logger.info("Worker started")
        swept = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() - swept > SWEEP_SECONDS:
                    swept = time.monotonic()
                    for tenant in tenancy.all_tenants(pool):
                        upkeep.sweep_incoming(runner(tenant["id"]))
                job = queue.claim()
                if job is None:
                    stop.wait(settings.worker_poll_seconds)
                elif job.tenant_id is None:
                    queue.fail(job, "Job has no tenant", retry=False)
                else:
                    process_job(queue, job, JobHandlers(runner(job.tenant_id), queue))
            except (Error, PoolTimeout):
                logger.exception("Worker database operation failed")
                stop.wait(settings.worker_poll_seconds)
            except OSError:
                logger.exception("Could not sweep incoming uploads")
    finally:
        pool.close()
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
