from __future__ import annotations

import base64
import json
import urllib.request
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from paperlark.core.config import Settings

Answer = TypeVar("Answer", bound=BaseModel)


def generate_json(
    settings: Settings, model: str, prompt: str, schema: type[Answer],
    images: list[bytes] | None = None,
) -> Answer:
    """One Ollama call whose answer must match the given schema."""
    request_data: dict[str, object] = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema.model_json_schema(),
        "prompt": prompt,
        "options": {"temperature": 0},
    }
    if images:
        request_data["images"] = [base64.b64encode(image).decode("ascii") for image in images]
    request = urllib.request.Request(
        settings.vision_url.rstrip("/") + "/api/generate",
        data=json.dumps(request_data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        body = json.load(response)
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


def embed(settings: Settings, texts: list[str]) -> list[list[float]]:
    """Embedding vectors for the given texts, in order, from the configured model."""
    request = urllib.request.Request(
        settings.vision_url.rstrip("/") + "/api/embed",
        data=json.dumps({"model": settings.embedding_model, "input": texts}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        body = json.load(response)
    vectors = body.get("embeddings") if isinstance(body, dict) else None
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ValueError("Embedding model returned an invalid response")
    return vectors
