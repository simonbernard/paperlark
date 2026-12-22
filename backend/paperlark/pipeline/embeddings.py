from __future__ import annotations

from typing import Any

from paperlark.core.config import Settings
from paperlark.pipeline.ingest import PipelineContext, StepResult
from paperlark.pipeline.llm import embed

STEP = "create_embeddings"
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


def page_text(page: dict[str, Any]) -> str:
    parts = [str(page["text"]).strip(), str(page.get("description") or "").strip()]
    return "\n\n".join(part for part in parts if part)


def chunk_pages(pages: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """Chunks never span pages, so every hit points to one page."""
    chunks = []
    for page in pages:
        for text in split_text(page_text(page)):
            chunks.append({
                "chunk": len(chunks), "page_from": page["page"], "page_to": page["page"],
                "text": text,
            })
    return chunks


def vectors(settings: Settings, texts: list[str]) -> list[list[float]]:
    result: list[list[float]] = []
    for offset in range(0, len(texts), BATCH_SIZE):
        result.extend(embed(settings, texts[offset:offset + BATCH_SIZE]))
    if any(len(vector) != DIMENSION for vector in result):
        raise ValueError(f"Embedding model must return {DIMENSION} dimensions")
    return result


def query_vector(settings: Settings, query: str) -> list[float]:
    return vectors(settings, [QUERY_INSTRUCTION + query.strip()])[0]


def create(context: PipelineContext) -> StepResult:
    settings, pages = context.settings, context.embedding_input
    if settings is None or pages is None:
        raise ValueError("Pages and settings are required")
    chunks = chunk_pages(pages)
    for chunk, vector in zip(chunks, vectors(settings, [chunk["text"] for chunk in chunks])):
        chunk["embedding"] = vector
    return StepResult(
        STEP, "succeeded", chunk_count=len(chunks), chunks=chunks, model=settings.embedding_model,
    )
