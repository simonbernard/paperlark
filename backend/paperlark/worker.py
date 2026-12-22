import logging
import signal
from threading import Event, Thread
from types import FrameType
from typing import Any

from psycopg import Error
from psycopg_pool import PoolTimeout

from paperlark.core.config import Settings
from paperlark.core.logging import configure_logging
from paperlark.db.migrations import schema_is_current
from paperlark.db.pool import create_pool
from paperlark.jobs.handlers import handle_job
from paperlark.jobs.queue import Job, JobQueue

logger = logging.getLogger(__name__)


def process_job(queue: JobQueue, job: Job) -> None:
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
            result = handle_job(job.kind, job.payload)
        except Exception as exc:
            logger.exception("Job %s failed on attempt %s", job.id, job.attempts)
            failure = exc
    finally:
        finished.set()
        thread.join()

    if lease_lost.is_set():
        logger.error("Discarding result for job %s after lease loss", job.id)
    elif failure is not None:
        if not queue.fail(job, str(failure)):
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
    queue = JobQueue(pool, settings.worker_lease_seconds, settings.worker_max_attempts)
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
        logger.info("Worker started")
        while not stop.is_set():
            try:
                job = queue.claim()
                if job is None:
                    stop.wait(settings.worker_poll_seconds)
                else:
                    process_job(queue, job)
            except (Error, PoolTimeout):
                logger.exception("Worker database operation failed")
                stop.wait(settings.worker_poll_seconds)
    finally:
        pool.close()
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
