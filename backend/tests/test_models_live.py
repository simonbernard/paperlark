"""Tests against the configured models: run with PAPERLARK_MODEL_TESTS=1 and a reachable MODEL_URL.

They check what the pipelines rely on, not exact wording: the vision model
reads a document page and describes a photo, the text model answers document
and photo facts that pass validation without a retry, matching picks the obviously right folder,
and embeddings rank a fitting passage first. Run them before changing a
prompt, a prompt version, or a model setting. They are slow on a CPU.
"""

from __future__ import annotations

import io
import logging
import math
import os
import time
from unittest.mock import patch
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw, ImageFont

from paperlark.core.config import Settings
from paperlark.core.models import OllamaClient
from paperlark.library.folders import Folder
from paperlark.library.knowledge import Knowledge
from paperlark.library.matching import MatchAnswer, MatchInput, choose, render_prompt
from paperlark.pipeline.facts.answer import (
    DocumentFactsAnswer, PhotoFactsAnswer, validate_document_answer, validate_photo_answer,
)
from paperlark.pipeline.facts.prompt import (
    CORE_KEYS, AttributeKey, FactsInput, render_document_prompt, render_photo_prompt,
)
from paperlark.core.embeddings import query_vector, vectors
from paperlark.pipeline.types import Page
from paperlark.pipeline.vision import describe_photo, read_page

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        os.environ.get("PAPERLARK_MODEL_TESTS") != "1",
        reason="Model tests need PAPERLARK_MODEL_TESTS=1 and a running model server",
    ),
]
logger = logging.getLogger(__name__)


def configured() -> Settings:
    """Model settings from the environment, as the worker reads them; no database is needed."""
    with patch.dict(os.environ, {"DATABASE_URL": os.environ.get("DATABASE_URL") or "unused"}):
        return Settings.from_env()


SETTINGS = configured()

INVOICE = (
    "Stadtwerke Musterstadt GmbH\nHauptstraße 1, 12345 Musterstadt\n\n"
    "Rechnung Nr. 2024-118\nRechnungsdatum: 03.12.2024\n\n"
    "Stromlieferung November 2024\nVerbrauch: 312 kWh\n"
    "Gesamtbetrag: 84,20 EUR\nZahlbar bis 17.12.2024"
)
LETTER = (
    "Liebe Oma,\n\nvielen Dank für das schöne Geburtstagsgeschenk! "
    "Wir waren am Wochenende im Zoo und haben Elefanten gesehen.\n\nViele Grüße, Lena"
)


@pytest.fixture(scope="module")
def models() -> OllamaClient:
    return OllamaClient(SETTINGS.model_url)


def timed(name: str, call):
    started = time.monotonic()
    result = call()
    logger.warning("%s took %.1f s", name, time.monotonic() - started)
    return result


def jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def receipt_image() -> bytes:
    font = ImageFont.load_default(size=44)
    image = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(image)
    lines = ["BÄCKEREI SONNE", "Brötchen 4x       2,40", "Kaffee            3,10",
             "Kuchen            7,00", "", "SUMME EUR        12,50", "", "03.12.2024  10:42"]
    for index, line in enumerate(lines):
        draw.text((80, 120 + index * 110), line, fill="black", font=font)
    return jpeg(image)


def landscape_image() -> bytes:
    image = Image.new("RGB", (1200, 800))
    draw = ImageDraw.Draw(image)
    for y in range(480):
        draw.line([(0, y), (1200, y)], fill=(90 + y // 8, 150 + y // 10, 235))
    draw.ellipse((900, 80, 1040, 220), fill=(255, 220, 90))
    draw.polygon([(0, 520), (300, 330), (650, 520), (950, 360), (1200, 520), (1200, 800), (0, 800)],
                 fill=(70, 140, 60))
    draw.rectangle((560, 560, 590, 700), fill=(100, 70, 40))
    draw.ellipse((500, 440, 650, 600), fill=(40, 110, 45))
    return jpeg(image)


def facts_input(text: str, description: str | None = None) -> FactsInput:
    return FactsInput(
        language="de", profile="Privathaushalt Familie Muster in Musterstadt.",
        pages=(Page(1, text, "vision" if description else "text_layer", description,
                    "model" if description else None),),
        keys=(
            AttributeKey("partner", "text", "The organization or person the document is with, other than the owner."),
            AttributeKey("gross_amount", "number", "Total amount stated on the document, including tax."),
            AttributeKey("currency", "text", "ISO currency code of the amount."),
            AttributeKey("document_number", "text", "The document's own number."),
            AttributeKey("due_date", "date", "Payment due date."),
            AttributeKey("location", "text", "Place shown in or concerned by the document or photo."),
        ),
        tags=(), extension=".pdf",
    )


def test_vision_reads_a_page_and_describes_a_photo(models):
    photo = timed("vision photo", lambda: describe_photo(models, SETTINGS.vision_model, landscape_image(), "de"))
    receipt = timed("vision receipt", lambda: read_page(models, SETTINGS.vision_model, receipt_image(), "de"))
    assert photo.description.strip()
    assert "12,50" in receipt.visible_text or "12.50" in receipt.visible_text


def test_facts_of_a_photo_pass_validation_without_a_retry(models):
    facts = facts_input("", "A green hill with a tree under a blue sky and the sun.")
    answer = timed("photo facts", lambda: models.generate_json(
        SETTINGS.text_model, render_photo_prompt(facts), PhotoFactsAnswer,
    ))
    result = validate_photo_answer(facts, answer)
    assert result["tags"]
    assert not {"document_type", "document_date"} & {item["key"] for item in result["attributes"]}


def test_facts_of_an_invoice_pass_validation_without_a_retry(models):
    facts = facts_input(INVOICE)
    answer = timed("facts", lambda: models.generate_json(
        SETTINGS.text_model, render_document_prompt(facts), DocumentFactsAnswer,
    ))
    result = validate_document_answer(facts, answer)
    values = {item["key"]: item for item in result["attributes"]}
    assert set(CORE_KEYS) <= set(values)
    assert values["document_type"]["value"] == "invoice"
    assert values["document_date"]["value_date"] == "2024-12-03"
    assert result["filename"].endswith(".pdf")
    assert "Stadtwerke" in values["partner"]["value"]


def test_matching_picks_the_fitting_folder(models):
    folders = tuple(
        Folder(uuid4(), "documents", None, name, name, description)
        for name, description in (
            ("Strom", "Stromrechnungen und Verträge mit dem Energieversorger"),
            ("Versicherungen", "Policen und Schreiben von Versicherungen"),
            ("Urlaub", "Reisebuchungen und Urlaubsfotos"),
        )
    )
    input = MatchInput(
        document_id=uuid4(), analysis_id=uuid4(), library="documents",
        knowledge=Knowledge(folders), language="de", inbox=True, current=None, rejected=frozenset(),
        summary=f"File name: 2024-12-03 Stadtwerke Rechnung.pdf\n\n{INVOICE}",
    )
    answer = timed("matching", lambda: models.generate_json(
        SETTINGS.text_model, render_prompt(input), MatchAnswer,
    ))
    choice = choose(input, answer)
    by_path = {folder.id: folder.path for folder in folders}
    assert choice.filed is not None and by_path[choice.filed[0]] == "Strom"


def test_embeddings_rank_the_fitting_passage_first(models):
    passages = timed("embeddings", lambda: vectors(models, SETTINGS.embedding_model, [INVOICE, LETTER]))
    query = query_vector(models, SETTINGS, "Wie hoch war die Stromrechnung im November?")

    def similarity(vector: list[float]) -> float:
        dot = sum(a * b for a, b in zip(query, vector))
        return dot / (math.sqrt(sum(a * a for a in query)) * math.sqrt(sum(b * b for b in vector)))

    assert all(len(vector) == 1024 for vector in passages)
    assert similarity(passages[0]) > similarity(passages[1])
