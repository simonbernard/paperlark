"""Job kinds the worker runs."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from paperlark.jobs.kinds import MATCH_LIBRARY, PROCESS_UPLOAD
from paperlark.jobs.queue import Job
from paperlark.library import upkeep
from paperlark.pipeline.runner import Fence, Runner
from paperlark.pipeline.types import StepError


class PermanentFailure(Exception):
    """Retrying the job unchanged cannot succeed."""


Handler = Callable[[Job, Fence], dict[str, Any]]


class JobHandlers:
    def __init__(self, runner: Runner) -> None:
        self.runner = runner

    def __call__(self, job: Job, fence: Fence) -> dict[str, Any]:
        if job.kind == PROCESS_UPLOAD:
            return self.process_upload(job, fence)
        if job.kind == MATCH_LIBRARY:
            return self.match_library(fence)
        raise PermanentFailure(f"Unknown job kind: {job.kind}")

    def process_upload(self, job: Job, fence: Fence) -> dict[str, Any]:
        try:
            upload_id = UUID(str(job.payload["upload_id"]))
        except (KeyError, ValueError):
            raise PermanentFailure("Invalid upload job payload") from None
        try:
            return self.runner.process(upload_id, fence)
        except StepError as exc:
            if exc.transient:
                raise
            raise PermanentFailure(str(exc)) from exc

    def match_library(self, fence: Fence) -> dict[str, Any]:
        runner = self.runner
        return upkeep.match_library(runner.store.pool, runner.models, runner.settings, fence)
