from __future__ import annotations

import base64
import json
import urllib.request
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

Answer = TypeVar("Answer", bound=BaseModel)


class TruncatedAnswer(ValueError):
    """The answer reached `max_tokens` and stopped mid-way; `partial` is what came so far.

    The message never contains the partial answer: it may hold document content.
    """

    def __init__(self, partial: str) -> None:
        super().__init__("Model answer stopped at the length limit")
        self.partial = partial


class ModelClient(Protocol):
    """Model calls the pipeline needs; steps receive an implementation, never a URL."""

    def generate_json(
        self, model: str, prompt: str, schema: type[Answer], images: list[bytes] | None = None,
        max_tokens: int | None = None,
    ) -> Answer: ...

    def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...


class OllamaClient:
    def __init__(self, url: str, timeout: float = 600) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout

    def post(self, path: str, data: dict[str, Any]) -> Any:
        request = urllib.request.Request(
            self.url + path,
            data=json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.load(response)

    def generate_json(
        self, model: str, prompt: str, schema: type[Answer], images: list[bytes] | None = None,
        max_tokens: int | None = None,
    ) -> Answer:
        """One call whose answer must match the given schema; `max_tokens` ends answers
        that run away, such as a model repeating itself, instead of waiting for the timeout."""
        request: dict[str, Any] = {
            "model": model,
            "stream": False,
            "think": False,
            "format": schema.model_json_schema(),
            "prompt": prompt,
            "options": {"temperature": 0, **({"num_predict": max_tokens} if max_tokens else {})},
        }
        if images:
            request["images"] = [base64.b64encode(image).decode("ascii") for image in images]
        body = self.post("/api/generate", request)
        if isinstance(body, dict) and body.get("done_reason") == "length":
            raise TruncatedAnswer(str(body.get("response") or ""))
        try:
            return schema.model_validate_json(body["response"])
        except ValidationError as exc:
            errors = sorted({
                error["type"]
                for error in exc.errors(include_input=False, include_context=False, include_url=False)
            })
            raise ValueError(f"Model returned an invalid response ({', '.join(errors)})") from None
        except (KeyError, TypeError):
            raise ValueError("Model returned an invalid response") from None

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """Embedding vectors for the given texts, in order."""
        body = self.post("/api/embed", {"model": model, "input": texts})
        vectors = body.get("embeddings") if isinstance(body, dict) else None
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Embedding model returned an invalid response")
        return vectors
