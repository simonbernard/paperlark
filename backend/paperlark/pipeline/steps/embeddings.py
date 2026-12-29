"""Last step of both pipelines: embed the analysis' text in chunks per page for semantic search.

Besides the pages, one chunk holds what the facts step wrote: subject, summary,
partner, and the other text facts with their labels, and the tags, all in the
tenant's language. A search in that language finds a document through it even
if the document's own text is in another one. This chunk belongs to no page.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from psycopg import Connection

from paperlark.core.embeddings import vector_literal, vectors
from paperlark.pipeline import analysis
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row
from paperlark.pipeline.types import Page, StepRun

CHUNK_CHARACTERS = 1500
OVERLAP_CHARACTERS = 200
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
    # None for the facts chunk, which belongs to no page.
    page_from: int | None
    page_to: int | None
    text: str
    embedding: tuple[float, ...] = ()


# What the facts chunk calls the tags, per tenant language.
TAGS_LABEL = {"de": "Schlagwörter", "en": "Tags"}


@dataclass(frozen=True)
class Analysis:
    pages: tuple[Page, ...]
    # "Label: value" lines of the text facts, and the tags line; empty without facts.
    facts: tuple[str, ...] = field(default_factory=tuple)


def load_facts(connection: Connection[Row], run_id: UUID) -> tuple[str, ...]:
    """The analysis' text facts with their labels in the tenant's language, and its tags.

    The document type is a code, not words, so it is left out.
    """
    settings = connection.execute("SELECT language FROM settings").fetchone()
    language = settings["language"] if settings else "de"
    rows = connection.execute(
        """
        SELECT k.labels ->> %(language)s AS label, a.value
        FROM analysis_attributes AS a JOIN attribute_keys AS k ON k.key = a.key
        WHERE a.analysis_id = %(run)s AND k.value_type = 'text' AND a.key <> 'document_type'
        ORDER BY array_position(ARRAY['subject', 'summary', 'partner'], a.key), a.key
        """,
        {"language": language, "run": run_id},
    ).fetchall()
    tags = [
        row["tag"] for row in connection.execute(
            "SELECT tag FROM analysis_tags WHERE analysis_id = %s ORDER BY lower(tag)", (run_id,),
        ).fetchall()
    ]
    lines = [f"{row['label']}: {row['value']}" for row in rows]
    if tags:
        lines.append(f"{TAGS_LABEL.get(language, 'Tags')}: {', '.join(tags)}")
    return tuple(lines)


def chunk_pages(pages: tuple[Page, ...], facts: tuple[str, ...] = ()) -> list[Chunk]:
    """Chunks never span pages, so every hit points to one page; the facts come last, on none."""
    chunks: list[Chunk] = []
    for page in pages:
        for text in split_text(page_text(page)):
            chunks.append(Chunk(len(chunks), page.page, page.page, text))
    if facts:
        chunks.append(Chunk(len(chunks), None, None, "\n".join(facts)))
    return chunks


NO_TEXT = "No text to embed."


class EmbeddingSummary(Summary):
    chunk_count: int
    model: str


class CreateEmbeddings(Step[Analysis, list[Chunk]]):
    name = "create_embeddings"
    failure = ("embedding_failed", "Could not create embeddings")
    detailed_errors = True
    summary = EmbeddingSummary

    def load(self, context: StepContext) -> Analysis:
        with context.store.connection() as connection:
            return Analysis(
                analysis.load_pages(connection, context.upload.id),
                load_facts(connection, context.upload.id),
            )

    def run(self, context: StepContext, input: Analysis) -> list[Chunk]:
        chunks = chunk_pages(input.pages, input.facts)
        embedded = vectors(
            context.models, context.settings.embedding_model, [chunk.text for chunk in chunks],
        )
        return [
            Chunk(chunk.chunk, chunk.page_from, chunk.page_to, chunk.text, tuple(vector))
            for chunk, vector in zip(chunks, embedded)
        ]

    def save(self, connection: Connection[Row], context: StepContext, output: list[Chunk]) -> StepRun:
        run_id = context.upload.id
        model = context.settings.embedding_model
        analysis.ensure(connection, run_id, context.upload.library)
        connection.execute("DELETE FROM analysis_chunks WHERE analysis_id = %s", (run_id,))
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO analysis_chunks (analysis_id, chunk, page_from, page_to, text, embedding, model)
                VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
                """,
                [
                    (
                        run_id, chunk.chunk, chunk.page_from, chunk.page_to, chunk.text,
                        vector_literal(chunk.embedding), model,
                    )
                    for chunk in output
                ],
            )
        connection.execute(
            "UPDATE analyses SET embedding_model = %s, updated_at = now() WHERE id = %s",
            (model, run_id),
        )
        if not output:
            return self.skipped(NO_TEXT, chunk_count=0, model=model)
        return self.succeeded(chunk_count=len(output), model=model)
