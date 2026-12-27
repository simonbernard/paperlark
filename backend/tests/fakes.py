"""A model client for tests: scripted answers per answer schema, every call recorded."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

DIMENSION = 1024


def fake_embed(texts: list[str]) -> list[list[float]]:
    """Deterministic vectors: texts mentioning "Rechnung" point one way, all others another."""
    return [
        [1.0, 0.0] + [0.0] * (DIMENSION - 2) if "rechnung" in text.lower()
        else [0.0, 1.0] + [0.0] * (DIMENSION - 2)
        for text in texts
    ]


@dataclass(frozen=True)
class Call:
    schema: type[BaseModel] | None
    model: str
    prompt: str
    images: tuple[bytes, ...] = ()
    texts: tuple[str, ...] = ()


@dataclass
class FakeModelClient:
    """Answers `generate_json` from `answers[schema]` and `embed` from `embedding`.

    An answer is a model instance, an exception to raise, a callable that gets
    the prompt, or a list of those used one per call (the last one repeats).
    """

    answers: dict[type[BaseModel], Any] = field(default_factory=dict)
    embedding: Callable[[list[str]], list[list[float]]] | Exception = fake_embed
    calls: list[Call] = field(default_factory=list)

    def generate_json(
        self, model: str, prompt: str, schema: type[BaseModel], images: list[bytes] | None = None,
        max_tokens: int | None = None,
    ) -> Any:
        self.calls.append(Call(schema, model, prompt, tuple(images or ())))
        if schema not in self.answers:
            raise AssertionError(f"No scripted answer for {schema.__name__}")
        answer = self.answers[schema]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        return answer(prompt) if callable(answer) and not isinstance(answer, BaseModel) else answer

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        self.calls.append(Call(None, model, "", texts=tuple(texts)))
        if isinstance(self.embedding, Exception):
            raise self.embedding
        return self.embedding(texts)

    def calls_for(self, schema: type[BaseModel] | None) -> list[Call]:
        """Calls that asked for this schema; `None` selects embedding calls."""
        return [call for call in self.calls if call.schema is schema]

    def reset(self) -> None:
        self.calls.clear()
