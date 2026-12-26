"""Runs one step for one upload: checks, locks, reuse, error handling, and storage."""

from __future__ import annotations

import fcntl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg_pool import ConnectionPool

from paperlark.core.config import Settings
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.models import ModelClient, OllamaClient
from paperlark.pipeline.step import Step, StepContext
from paperlark.pipeline.steps import FILING, GATE, STEPS
from paperlark.pipeline.steps.receive import check_source
from paperlark.pipeline.store import PipelineStore, Row, require_content
from paperlark.pipeline.types import (
    PrerequisiteMissing, StaleRun, StepError, StepFailed, StepRun, Upload,
)

# Called inside the storing transaction; False means the caller lost its claim (e.g. a job lease).
Fence = Callable[[Connection[Row]], bool]
SATISFIED = {"succeeded", "skipped"}


class Runner:
    def __init__(
        self, pool: ConnectionPool, settings: Settings, models: ModelClient | None = None,
        steps: tuple[Step, ...] = STEPS,
    ) -> None:
        self.settings = settings
        self.store = PipelineStore(pool)
        self.incoming = Incoming(settings.data_dir)
        self.models = models or OllamaClient(settings.model_url)
        self.steps = {step.name: step for step in steps}

    def run(self, upload_id: UUID, name: str, fence: Fence | None = None) -> dict[str, Any]:
        """Run a step and return its stored result. Raises `StepError` after recording a failure."""
        step = self.steps[name]
        self.store.get(upload_id)
        with self.incoming.lock(upload_id):
            upload = self.upload(upload_id)
            runs = self.store.runs(upload_id)
            self.check_requirements(step, runs)
            context = StepContext(
                upload, self.settings.data_dir, self.settings, self.models, self.store,
                self.incoming, rerun=name in runs,
            )
            with self.content_lock(step, upload_id):
                run = self.execute(step, context, fence)
            step.after_commit(context, run)
        with self.store.connection() as connection:
            return self.present(connection, upload_id, step, run)

    def process(self, upload_id: UUID, fence: Fence | None = None) -> dict[str, Any]:
        """Run every step that has not succeeded yet, in order; resumes after crashes and retries.

        Stops when the upload is rejected. Raises `StepError` when a step fails.
        """
        for step in self.steps.values():
            stored = self.store.runs(upload_id).get(step.name)
            if stored is not None and stored["status"] in SATISFIED:
                continue
            if self.run(upload_id, step.name, fence)["status"] == "failed":
                break
        return {"upload_id": str(upload_id), "state": self.store.get(upload_id)["state"]}

    def describe(self, upload_id: UUID) -> dict[str, Any]:
        row = self.store.get(upload_id)
        self.upload(upload_id)
        runs = self.stored_runs(upload_id)
        with self.store.connection() as connection:
            steps = [
                self.present(connection, upload_id, step, runs[step.name])
                if step.name in runs else {"step": step.name, "status": "pending"}
                for step in self.steps.values()
            ]
        return {
            "upload_id": str(upload_id),
            "original_filename": row["original_filename"],
            "size_bytes": row["size_bytes"],
            "declared_mime_type": row["declared_mime_type"],
            "state": row["state"],
            "storage_path": self.incoming.relative_directory(upload_id),
            "steps": steps,
        }

    def results(self, upload_id: UUID) -> dict[str, dict[str, Any]]:
        """Stored results by step name, as `run` and `describe` present them."""
        runs = self.stored_runs(upload_id)
        with self.store.connection() as connection:
            return {
                name: self.present(connection, upload_id, self.steps[name], run)
                for name, run in runs.items()
            }

    def upload(self, upload_id: UUID) -> Upload:
        """The upload with its current source, which must still be the completed file."""
        upload = self.store.upload(upload_id, self.incoming.source(upload_id))
        check_source(upload)
        return upload

    def stored_runs(self, upload_id: UUID) -> dict[str, StepRun]:
        runs = {}
        for name, row in self.store.runs(upload_id).items():
            step = self.steps.get(name)
            if step is None:
                # Runs of steps that no longer exist are history, not current state.
                continue
            result = row["result"] or {}
            if row["status"] in SATISFIED:
                summary = step.summary.model_validate(result).model_dump(exclude_none=True)
            elif row["status"] == "failed" and set(result) <= set(step.summary.model_fields):
                summary = result
            else:
                raise ValueError("Invalid stored step result")
            runs[name] = StepRun(name, row["status"], summary, row["error_code"], row["message"])
        return runs

    def present(
        self, connection: Connection[Row], upload_id: UUID, step: Step, run: StepRun,
    ) -> dict[str, Any]:
        values = run.as_dict()
        if run.status == "succeeded":
            values.update(step.view(connection, upload_id))
        return values

    def requirements(self, step: Step) -> list[str]:
        """All steps this one depends on, directly or through other steps."""
        names: list[str] = []
        pending = list(step.requires)
        while pending:
            name = pending.pop(0)
            if name not in names:
                names.append(name)
                pending.extend(self.steps[name].requires)
        return names

    def check_requirements(self, step: Step, runs: dict[str, Row]) -> None:
        for name in self.requirements(step):
            run = runs.get(name)
            if run is None:
                raise PrerequisiteMissing(f"Run {name} before {step.name}")
            if run["status"] not in SATISFIED:
                raise PrerequisiteMissing(f"{name} did not succeed; {step.name} cannot run")

    @contextmanager
    def content_lock(self, step: Step, upload_id: UUID) -> Iterator[None]:
        """Serialize steps writing data of the same bytes, whichever upload carries them."""
        if not step.content_scoped:
            yield
            return
        with self.store.connection() as connection:
            content = require_content(connection, upload_id)
        folder = self.settings.data_dir / "archive" / content.sha256[:2]
        with (folder / f".{content.sha256}.steps.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield

    def execute(self, step: Step, context: StepContext, fence: Fence | None) -> StepRun:
        try:
            reused = None if context.rerun else step.reuse(context)
            if reused is not None:
                return self.store_run(context.upload.id, fence, lambda _connection: reused)
            output = step.run(context, step.load(context))
            return self.store_run(
                context.upload.id, fence,
                lambda connection: step.save(connection, context, output), step.lock,
            )
        except StepFailed as exc:
            failed = StepRun(step.name, "failed", error_code=exc.code, message=exc.message)
            self.store_run(context.upload.id, fence, lambda _connection: failed)
            raise StepError(failed, transient=False) from exc
        except (OSError, ValueError) as exc:
            code, message = step.failure
            if step.detailed_errors:
                message = f"{message}: {exc}"[:500]
            failed = StepRun(step.name, "failed", error_code=code, message=message)
            self.store_run(context.upload.id, fence, lambda _connection: failed)
            raise StepError(failed, transient=isinstance(exc, OSError)) from exc

    def store_run(
        self, upload_id: UUID, fence: Fence | None,
        save: Callable[[Connection[Row]], StepRun],
        lock: Callable[[Connection[Row]], None] | None = None,
    ) -> StepRun:
        with self.store.transaction() as connection:
            if lock is not None:
                lock(connection)
            if fence is not None and not fence(connection):
                raise StaleRun("The claim on this work was lost; the result is discarded")
            run = save(connection)
            self.store.save_run(connection, upload_id, run)
            self.store.refresh_state(connection, upload_id, GATE, FILING)
        return run
