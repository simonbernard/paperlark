"""Facts from an analysis' pages by a text model; each library has its own prompt and answer."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel

from paperlark.core.models import ModelClient
from paperlark.pipeline.facts.prompt import FactsInput
from paperlark.pipeline.facts.store import load_facts, load_input, save_facts
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import Library, StepRun


class FactsSummary(Summary):
    model: str
    prompt_version: int
    # Why the first answer was rejected; names fields only, never document content.
    retried: str | None = None


class FactsStep(Step[FactsInput, dict[str, Any]]):
    """Asks once, and once more telling the model why its answer was rejected."""

    library: ClassVar[Library]
    prompt_version: ClassVar[int]
    answer: ClassVar[type[BaseModel]]
    render: ClassVar[Callable[[FactsInput], str]]
    # Called with the input, the answer, and whether this is the lenient last attempt.
    validate: ClassVar[Callable[..., dict[str, Any]]]
    failure = ("facts_extraction_failed", "Could not extract facts")
    detailed_errors = True
    summary = FactsSummary

    def ask(self, models: ModelClient, model: str, facts: FactsInput) -> dict[str, Any]:
        prompt = self.render(facts)
        try:
            return self.validate(facts, models.generate_json(model, prompt, self.answer))
        except ValueError as exc:
            retry = (
                f"{prompt}\n\n## Previous answer rejected\n\n{exc}. "
                "Answer again and follow all rules above."
            )
            # The last attempt: what can be repaired is, rather than losing all facts.
            answer = self.validate(facts, models.generate_json(model, retry, self.answer), True)
            return {**answer, "retried": str(exc)[:300]}

    def load(self, context: StepContext) -> FactsInput:
        with context.store.connection() as connection:
            return load_input(connection, context.upload.id, self.library)

    def run(self, context: StepContext, input: FactsInput) -> dict[str, Any]:
        return self.ask(context.models, context.settings.text_model, input)

    def save(
        self, connection: Connection[Row], context: StepContext, output: dict[str, Any],
    ) -> StepRun:
        model = context.settings.text_model
        save_facts(connection, context.upload.id, self.library, output, model, self.prompt_version)
        return self.succeeded(
            model=model, prompt_version=self.prompt_version, retried=output.get("retried"),
        )

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        return {"facts": load_facts(connection, upload_id)}
