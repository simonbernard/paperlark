"""Job kinds the worker runs."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from paperlark.jobs import library_match
from paperlark.jobs.fence import Fence
from paperlark.jobs.kinds import MATCH_LIBRARY, PROCESS_UPLOAD
from paperlark.jobs.queue import Job, JobQueue
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.types import StepError


class PermanentFailure(Exception):
    """Retrying the job unchanged cannot succeed."""


Handler = Callable[[Job, Fence], dict[str, Any]]


class JobHandlers:
    def __init__(self, runner: Runner, queue: JobQueue | None = None) -> None:
        self.runner = runner
        # Without a queue the library job never yields (e.g. in tests).
        self.queue = queue

    def __call__(self, job: Job, fence: Fence) -> dict[str, Any]:
        if job.kind == PROCESS_UPLOAD:
            return self.process_upload(job, fence)
        if job.kind == MATCH_LIBRARY:
            return self.match_library(job, fence)
        raise PermanentFailure(f"Unknown job kind: {job.kind}")

    def process_upload(self, job: Job, fence: Fence) -> dict[str, Any]:
        try:
            upload_id = UUID(str(job.payload["upload_id"]))
        except (KeyError, ValueError):
            raise PermanentFailure("Invalid upload job payload") from None
        try:
            return self.runner.process(upload_id, fence)
        except StepError as exc:
            if not exc.transient or job.attempts >= job.max_attempts:
                # The last attempt failed: the file leaves the incoming folder for good.
                self.runner.quarantine(upload_id)
            if exc.transient:
                raise
            raise PermanentFailure(str(exc)) from exc

    def match_library(self, job: Job, fence: Fence) -> dict[str, Any]:
        runner, queue = self.runner, self.queue

        def should_yield() -> bool:
            return queue is not None and queue.waiting_above(job.priority)

        return library_match.match_library(
            runner.store.pool, runner.models, runner.settings, fence, should_yield,
        )
