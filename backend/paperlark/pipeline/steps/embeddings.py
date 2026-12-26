"""Step 8: embed text chunks per page for semantic search; independent of filing."""

from __future__ import annotations

from dataclasses import dataclass

from psycopg import Connection

from paperlark.core.config import Settings
from paperlark.pipeline.models import ModelClient
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, load_pages, require_content
from paperlark.pipeline.types import Page, StepRun

# Must match the vector column in migration 20261222_0011.
DIMENSION = 1024
CHUNK_CHARACTERS = 1500
OVERLAP_CHARACTERS = 200
BATCH_SIZE = 16
# Qwen3 embeddings expect an instruction on the query side only.
QUERY_INSTRUCTION = (
    "Instruct: Given a search query, retrieve relevant passages from personal "
    "documents and photo descriptions\nQuery: "
)
BOUNDARIES = ("\n\n", "\n", ". ", " ")


def split_text(text: str, size: int = CHUNK_CHARACTERS, overlap: int = OVERLAP_CHARACTERS) -> list[str]:
    """Windows of at most `size` characters, cut at paragraph, line, sentence, or word ends."""
    text = text.strip()
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            window = text[start:end]
            for boundary in BOUNDARIES:
                cut = window.rfind(boundary)
                if cut > size // 2:
                    end = start + cut + len(boundary)
                    break
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        # Start the next window a little earlier, at a word start.
        following = max(end - overlap, start + 1)
        space = text.find(" ", following, end)
        start = space + 1 if space != -1 else following
    return chunks


def page_text(page: Page) -> str:
    parts = [page.text.strip(), (page.description or "").strip()]
    return "\n\n".join(part for part in parts if part)


@dataclass(frozen=True)
class Chunk:
    chunk: int
    page_from: int
    page_to: int
    text: str
    embedding: tuple[float, ...] = ()


def chunk_pages(pages: tuple[Page, ...]) -> list[Chunk]:
    """Chunks never span pages, so every hit points to one page."""
    chunks: list[Chunk] = []
    for page in pages:
        for text in split_text(page_text(page)):
            chunks.append(Chunk(len(chunks), page.page, page.page, text))
    return chunks


def vectors(models: ModelClient, model: str, texts: list[str]) -> list[list[float]]:
    result: list[list[float]] = []
    for offset in range(0, len(texts), BATCH_SIZE):
        result.extend(models.embed(model, texts[offset:offset + BATCH_SIZE]))
    if any(len(vector) != DIMENSION for vector in result):
        raise ValueError(f"Embedding model must return {DIMENSION} dimensions")
    return result


def query_vector(models: ModelClient, settings: Settings, query: str) -> list[float]:
    return vectors(models, settings.embedding_model, [QUERY_INSTRUCTION + query.strip()])[0]


def vector_literal(vector: tuple[float, ...] | list[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


class EmbeddingSummary(Summary):
    chunk_count: int
    model: str
    reused: bool


class CreateEmbeddings(Step[tuple[Page, ...], list[Chunk]]):
    name = "create_embeddings"
    requires = ("extract_content",)
    failure = ("embedding_failed", "Could not create embeddings")
    detailed_errors = True
    content_scoped = True
    summary = EmbeddingSummary

    def reuse(self, context: StepContext) -> StepRun | None:
        """Chunks belong to the bytes; reuse those embedded with the current model."""
        model = context.settings.embedding_model
        with context.store.connection() as connection:
            row = connection.execute(
                """
                SELECT count(*) AS count FROM uploads AS u
                JOIN content_chunks AS ch ON ch.content_id = u.content_id
                WHERE u.id = %s AND ch.model = %s
                """,
                (context.upload.id, model),
            ).fetchone()
        if row is None or not row["count"]:
            return None
        return self.succeeded(chunk_count=row["count"], model=model, reused=True)

    def load(self, context: StepContext) -> tuple[Page, ...]:
        with context.store.connection() as connection:
            return load_pages(connection, context.upload.id)

    def run(self, context: StepContext, input: tuple[Page, ...]) -> list[Chunk]:
        chunks = chunk_pages(input)
        embedded = vectors(
            context.models, context.settings.embedding_model, [chunk.text for chunk in chunks],
        )
        return [
            Chunk(chunk.chunk, chunk.page_from, chunk.page_to, chunk.text, tuple(vector))
            for chunk, vector in zip(chunks, embedded)
        ]

    def save(self, connection: Connection[Row], context: StepContext, output: list[Chunk]) -> StepRun:
        content = require_content(connection, context.upload.id)
        model = context.settings.embedding_model
        connection.execute("DELETE FROM content_chunks WHERE content_id = %s", (content.id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO content_chunks (content_id, chunk, page_from, page_to, text, embedding, model)
                VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
                """,
                [
                    (
                        content.id, chunk.chunk, chunk.page_from, chunk.page_to, chunk.text,
                        vector_literal(chunk.embedding), model,
                    )
                    for chunk in output
                ],
            )
        if not output:
            return StepRun(
                self.name, "skipped",
                self.summary(chunk_count=0, model=model, reused=False).model_dump(),
                message="No text to embed.",
            )
        return self.succeeded(chunk_count=len(output), model=model, reused=False)

