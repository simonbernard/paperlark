"""The contract every pipeline step implements; see steps/ for the steps themselves."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Generic, TypeVar
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, ConfigDict

from paperlark.core.config import Settings
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.models import ModelClient
from paperlark.pipeline.store import PipelineStore, Row
from paperlark.pipeline.types import StepRun, Upload

Input = TypeVar("Input")
Output = TypeVar("Output")


@dataclass(frozen=True)
class StepContext:
    upload: Upload
    data_dir: Path
    settings: Settings
    models: ModelClient
    store: PipelineStore
    incoming: Incoming
    # The upload already ran this step: compute again instead of reusing results.
    rerun: bool = False


class Summary(BaseModel):
    """The small JSON result a step logs in step_runs; subclasses list their fields."""

    model_config = ConfigDict(extra="forbid")


class Step(ABC, Generic[Input, Output]):
    """One pipeline stage.

    The runner checks `requires`, calls `reuse` for uploads that did not run the
    step yet, otherwise `load` (database and files) and `run` (the actual work,
    without database access or open transactions), then `save` inside one
    transaction, and `after_commit` for file moves that must follow the commit.
    Exceptions from `load` and `run` become a failed run with `failure`; a
    `StepFailed` carries its own code. Steps must be idempotent. Locks `save`
    needs are taken in `lock`, before the runner's fence, so every writer
    acquires locks in the same order.
    """

    name: ClassVar[str]
    requires: ClassVar[tuple[str, ...]] = ()
    failure: ClassVar[tuple[str, str]]
    # Exception messages of this step explain model or input problems without document text.
    detailed_errors: ClassVar[bool] = False
    # The step writes data of the content (the bytes) and runs under the content lock.
    content_scoped: ClassVar[bool] = False
    summary: ClassVar[type[Summary]] = Summary

    def reuse(self, context: StepContext) -> StepRun | None:
        """Return a run if results for identical bytes already exist; nothing is saved but the run."""
        return None

    @abstractmethod
    def load(self, context: StepContext) -> Input: ...

    @abstractmethod
    def run(self, context: StepContext, input: Input) -> Output: ...

    @abstractmethod
    def save(self, connection: Connection[Row], context: StepContext, output: Output) -> StepRun: ...

    def lock(self, connection: Connection[Row]) -> None:
        """Take locks `save` needs; the runner calls this before its fence (lock order)."""

    def after_commit(self, context: StepContext, run: StepRun) -> None:
        """Side effects that must only happen once the run is stored."""

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        """Domain data shown with a succeeded run, read from where it is stored."""
        return {}

    def succeeded(self, **summary: Any) -> StepRun:
        values = self.summary.model_validate(summary).model_dump(exclude_none=True)
        return StepRun(self.name, "succeeded", values)
