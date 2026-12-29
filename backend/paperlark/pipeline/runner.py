"""Runs the steps of one run (an upload or a move) through its library's pipeline.

Checks, locks, error handling, and storage are the same for every step.
"""

from __future__ import annotations

import fcntl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from psycopg import Connection

from paperlark.core.config import Settings
from paperlark.core.models import ModelClient, OllamaClient
from paperlark.db import tenancy
from paperlark.db.tenancy import TenantPool
from paperlark.jobs import fence as fencing
from paperlark.jobs.fence import Fence
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.step import Step, StepContext
from paperlark.pipeline.steps import PIPELINES, Pipeline
from paperlark.pipeline.store import PipelineStore, Row, require_content
from paperlark.pipeline.types import (
    Library, PrerequisiteMissing, StepError, StepFailed, StepNotFound, StepRun,
)

SATISFIED = {"succeeded", "skipped"}


class Runner:
    def __init__(
        self, pool: TenantPool, settings: Settings, models: ModelClient | None = None,
        pipelines: dict[Library, Pipeline] = PIPELINES,
    ) -> None:
        self.settings = settings
        self.store = PipelineStore(pool)
        self.data_dir = tenancy.data_dir(settings.data_dir, pool.tenant_id)
        self.incoming = Incoming(self.data_dir)
        self.models = models or OllamaClient(settings.model_url)
        self.pipelines = pipelines

    def pipeline(self, row: Row) -> Pipeline:
        return self.pipelines[row["library"]]

    def steps(self, row: Row) -> dict[str, Step]:
        """The steps of the run's pipeline, in order."""
        return {step.name: step for step in self.pipeline(row).steps(row["origin"])}

    def run(self, upload_id: UUID, name: str, fence: Fence | None = None) -> dict[str, Any]:
        """Run a step and return its stored result. Raises `StepError` after recording a failure."""
        row = self.store.get(upload_id)
        steps = self.steps(row)
        if name not in steps:
            raise StepNotFound(f"{name} is not a step of this run's pipeline")
        step = steps[name]
        with self.incoming.lock(upload_id):
            upload = self.store.upload(row, self.incoming.source(upload_id))
            self.check_requirements(list(steps).index(name), list(steps), self.store.runs(upload_id))
            context = StepContext(
                upload, self.settings, self.models, self.store, self.incoming, self.data_dir,
            )
            with self.content_lock(step, upload_id):
                run = self.execute(step, context, fence, self.pipeline(row).filing)
            step.after_commit(context, run)
        with self.store.connection() as connection:
            return self.present(connection, upload_id, step, run)

    def process(self, upload_id: UUID, fence: Fence | None = None) -> dict[str, Any]:
        """Run every step that has not succeeded yet, in order; resumes after crashes and retries.

        Stops when the upload is rejected. Raises `StepError` when a step fails.
        """
        for step in self.steps(self.store.get(upload_id)).values():
            stored = self.store.runs(upload_id).get(step.name)
            if stored is not None and stored["status"] in SATISFIED:
                continue
            if self.run(upload_id, step.name, fence)["status"] == "failed":
                break
        return {"upload_id": str(upload_id), "state": self.store.get(upload_id)["state"]}

    def quarantine(self, upload_id: UUID) -> None:
        """Take a finally failed upload's file out of the incoming folder.

        Archived bytes are kept in the archive, so the incoming copy is removed;
        otherwise the file moves to failed storage.
        """
        row = self.store.get(upload_id)
        with self.incoming.lock(upload_id):
            if row["content_id"] is not None:
                self.incoming.remove(upload_id)
            else:
                self.incoming.quarantine(upload_id)

    def describe(self, upload_id: UUID) -> dict[str, Any]:
        row = self.store.get(upload_id)
        runs = self.stored_runs(upload_id)
        with self.store.connection() as connection:
            steps = [
                self.present(connection, upload_id, step, runs[step.name])
                if step.name in runs else {"step": step.name, "status": "pending"}
                for step in self.steps(row).values()
            ]
        return {
            "upload_id": str(upload_id),
            "origin": row["origin"],
            "library": row["library"],
            # Where it goes: a folder path, the inbox, or a document it updates; else the root.
            "folder_path": row["folder_path"],
            "inbox": row["inbox"],
            "target_document_id": row["target_document_id"],
            # The document it created or updated, once registered.
            "document_id": row["document_id"],
            "created_at": row["created_at"],
            "original_filename": row["original_filename"],
            "size_bytes": row["size_bytes"],
            "declared_mime_type": row["declared_mime_type"],
            "state": row["state"],
            "steps": steps,
        }

    def results(self, upload_id: UUID) -> dict[str, dict[str, Any]]:
        """Stored results by step name, as `run` and `describe` present them."""
        steps = self.steps(self.store.get(upload_id))
        runs = self.stored_runs(upload_id)
        with self.store.connection() as connection:
            return {
                name: self.present(connection, upload_id, steps[name], run)
                for name, run in runs.items()
            }

    def stored_runs(self, upload_id: UUID) -> dict[str, StepRun]:
        steps = self.steps(self.store.get(upload_id))
        runs = {}
        for name, row in self.store.runs(upload_id).items():
            step = steps.get(name)
            if step is None:
                raise ValueError(f"Stored run of unknown step {name}")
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

    def check_requirements(self, position: int, names: list[str], runs: dict[str, Row]) -> None:
        """A step runs once every earlier step of its pipeline succeeded or was skipped."""
        for name in names[:position]:
            run = runs.get(name)
            if run is None:
                raise PrerequisiteMissing(f"Run {name} before {names[position]}")
            if run["status"] not in SATISFIED:
                raise PrerequisiteMissing(f"{name} did not succeed; {names[position]} cannot run")

    @contextmanager
    def content_lock(self, step: Step, upload_id: UUID) -> Iterator[None]:
        """Serialize steps writing data of the same bytes, whichever upload carries them."""
        if not step.content_scoped:
            yield
            return
        with self.store.connection() as connection:
            content = require_content(connection, upload_id)
        folder = self.data_dir / "archive" / content.sha256[:2]
        with (folder / f".{content.sha256}.steps.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield

    def execute(
        self, step: Step, context: StepContext, fence: Fence | None, filing: str,
    ) -> StepRun:
        upload_id = context.upload.id
        try:
            output = step.run(context, step.load(context))
            return self.store_run(
                upload_id, fence, filing,
                lambda connection: step.save(connection, context, output), step.lock,
            )
        except StepFailed as exc:
            failed = StepRun(step.name, "failed", error_code=exc.code, message=exc.message)
            self.store_run(upload_id, fence, filing, lambda _connection: failed)
            raise StepError(failed, transient=False) from exc
        except (OSError, ValueError) as exc:
            code, message = step.failure
            if step.detailed_errors:
                message = f"{message}: {exc}"[:500]
            failed = StepRun(step.name, "failed", error_code=code, message=message)
            self.store_run(upload_id, fence, filing, lambda _connection: failed)
            raise StepError(failed, transient=isinstance(exc, OSError)) from exc

    def store_run(
        self, upload_id: UUID, fence: Fence | None, filing: str,
        save: Callable[[Connection[Row]], StepRun],
        lock: Callable[[Connection[Row]], None] | None = None,
    ) -> StepRun:
        with self.store.transaction() as connection:
            if lock is not None:
                lock(connection)
            fencing.check(fence, connection)
            run = save(connection)
            self.store.save_run(connection, upload_id, run)
            self.store.refresh_state(connection, upload_id, filing)
        return run
