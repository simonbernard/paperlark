"""Embedding vectors shared by the embedding step (passages) and search (queries).

Vectors are stored with DIMENSION values. Qwen3 embeddings are trained so that
their first values form a good shorter vector (Matryoshka representation), so a
longer vector is cut to DIMENSION and normalized again; qwen3-embedding:4b
separated as well at 1024 values as at its full 2560 (tests/test_embedding_models_live.py).
"""

from __future__ import annotations

import math

from paperlark.core.config import Settings
from paperlark.core.models import ModelClient

# Must match the vector column in the migration.
DIMENSION = 1024
BATCH_SIZE = 16
# Qwen3 embeddings expect an instruction on the query side only.
QUERY_INSTRUCTION = (
    "Instruct: Given a search query, retrieve relevant passages from personal "
    "documents and photo descriptions\nQuery: "
)
# Below this cosine similarity a chunk does not count as meaning the same; every
# model has its own scale. Measured on a small sample (tests/test_embedding_models_live.py):
# with the 4b model every relevant chunk scored at least 0.49 and every other one at
# most 0.46; with the 0.6b model no single value separated all queries.
MIN_SIMILARITY = {"qwen3-embedding:4b": 0.47, "qwen3-embedding:0.6b": 0.4}
DEFAULT_MIN_SIMILARITY = 0.4


def min_similarity(model: str) -> float:
    return MIN_SIMILARITY.get(model, DEFAULT_MIN_SIMILARITY)


def shortened(vector: list[float]) -> list[float]:
    """The first DIMENSION values, normalized to length 1 again."""
    if len(vector) < DIMENSION:
        raise ValueError(f"Embedding model must return at least {DIMENSION} dimensions")
    if len(vector) == DIMENSION:
        return vector
    head = vector[:DIMENSION]
    length = math.sqrt(sum(value * value for value in head)) or 1.0
    return [value / length for value in head]


def vectors(models: ModelClient, model: str, texts: list[str]) -> list[list[float]]:
    result: list[list[float]] = []
    for offset in range(0, len(texts), BATCH_SIZE):
        result.extend(shortened(vector) for vector in models.embed(model, texts[offset:offset + BATCH_SIZE]))
    return result


def query_vector(models: ModelClient, settings: Settings, query: str) -> list[float]:
    return vectors(models, settings.embedding_model, [QUERY_INSTRUCTION + query.strip()])[0]


def vector_literal(vector: tuple[float, ...] | list[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"
