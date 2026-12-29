"""How well the configured search model reads queries: run with PAPERLARK_MODEL_TESTS=1.

Each case checks what matters for the results, not exact wording: the filters
a query states, no invented filters for queries that only name a topic, and
relative dates resolved against a fixed today. Compare models with

    PAPERLARK_MODEL_TESTS=1 SEARCH_MODEL=qwen3.5:4b scripts/test.sh -m model tests/test_search_live.py -o log_cli=true

which logs the time of every query.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest

from paperlark.core.config import Settings
from paperlark.core.models import OllamaClient
from paperlark.library.folders import Folder
from paperlark.search import planner
from paperlark.search.plan import (
    DateAttribute, DateRange, DocumentTypes, InFolder, NumberAttribute, TextAttribute,
)
from paperlark.search.planner import Reading
from paperlark.search.vocabulary import Key, Vocabulary

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        os.environ.get("PAPERLARK_MODEL_TESTS") != "1",
        reason="Model tests need PAPERLARK_MODEL_TESTS=1 and a running model server",
    ),
]
logger = logging.getLogger(__name__)

with patch.dict(os.environ, {"DATABASE_URL": os.environ.get("DATABASE_URL") or "unused"}):
    SETTINGS = Settings.from_env()

TODAY = date(2026, 12, 28)
CAR = Folder(uuid4(), "documents", None, "Auto", "Auto", None)
INSURANCE = Folder(uuid4(), "documents", CAR.id, "Versicherung", "Auto/Versicherung", None)
TAXES = Folder(uuid4(), "documents", None, "Steuern", "Steuern", None)


def key(name: str, value_type: str, description: str, de: str, en: str) -> Key:
    return Key(name, value_type, description, {"de": de, "en": en})  # type: ignore[arg-type]


VOCABULARY = Vocabulary(
    language="de",
    keys={item.key: item for item in (
        key("document_type", "text", "Kind of document, from the fixed list of document types.", "Dokumentart", "Document type"),
        key("document_date", "date", "Date the document itself states.", "Dokumentdatum", "Document date"),
        key("partner", "text", "The organization or person the document is with, other than the owner.", "Partner", "Partner"),
        key("gross_amount", "number", "Total amount stated on the document, including tax.", "Bruttobetrag", "Gross amount"),
        key("due_date", "date", "Payment due date.", "Fällig am", "Due date"),
        key("cancellation_deadline", "date", "Last date to cancel or give notice.", "Kündigungsfrist", "Cancellation deadline"),
        key("item", "text", "Item concerned, such as a vehicle, device, or property.", "Gegenstand", "Item"),
        key("tax_year", "number", "Tax or financial year the document concerns.", "Steuerjahr", "Tax year"),
        key("subject", "text", "Subject of the document in a few words.", "Betreff", "Subject"),
    )},
    folders=(CAR, INSURANCE, TAXES),
    tags=("Urlaub", "Telefon", "Strom", "Auto"),
    partners=("Telekom", "Stadtwerke Köln", "Allianz Versicherungs-AG", "BDO", "Dr. med. Weber"),
)

Check = Callable[[Reading], bool]


def of(reading: Reading, kind: type) -> list:
    return [item for item in reading.filters if isinstance(item, kind)]


def types(*names: str) -> Check:
    return lambda r: any(set(names) <= set(item.values) for item in of(r, DocumentTypes))


def partner(name: str) -> Check:
    return lambda r: any(
        item.key == "partner" and name.lower() in item.value.lower() for item in of(r, TextAttribute)
    )


def no_partner(r: Reading) -> bool:
    return not any(item.key == "partner" for item in of(r, TextAttribute))


def no_type(r: Reading) -> bool:
    return not of(r, DocumentTypes)


def no_date(r: Reading) -> bool:
    return not of(r, DateRange) and not of(r, DateAttribute)


def no_filters(r: Reading) -> bool:
    # Searching for photos may say so; that is not a restriction on the topic.
    return all(item.kind == "library" for item in r.filters)


def dated(low: date, high: date) -> Check:
    """A date range, on the document date or as `date`, within [low, high] and covering most of it."""
    def check(r: Reading) -> bool:
        ranges = of(r, DateRange) + [item for item in of(r, DateAttribute) if item.key == "document_date"]
        return any(
            item.min is not None and item.max is not None and low <= item.min <= item.max <= high
            and (item.max - item.min).days >= (high - low).days * 0.8
            for item in ranges
        )
    return check


def due(low: date, high: date) -> Check:
    return lambda r: any(
        item.key == "due_date" and item.min == low and item.max == high for item in of(r, DateAttribute)
    )


def at_least(amount: int) -> Check:
    return lambda r: any(
        item.key == "gross_amount" and item.min is not None and Decimal(amount) <= item.min <= Decimal(amount) + 1
        and item.max is None
        for item in of(r, NumberAttribute)
    )


def in_folder(folder: Folder) -> Check:
    return lambda r: any(item.folder_id == folder.id for item in of(r, InFolder))


def meaning(r: Reading) -> bool:
    return bool(r.meaning.strip())


def newest(r: Reading) -> bool:
    return r.sort == "newest"


def unsorted(r: Reading) -> bool:
    return r.sort == "relevance"


CASES: list[tuple[str, list[Check]]] = [
    ("Telekom Rechnungen 2024", [partner("Telekom"), types("invoice"), dated(date(2024, 1, 1), date(2024, 12, 31))]),
    ("alle Rechnungen vom letzten Jahr", [
        types("invoice"), dated(date(2025, 1, 1), date(2025, 12, 31)), no_partner, unsorted,
    ]),
    ("alle Bestellungen aus 2026", [types("order"), dated(date(2026, 1, 1), date(2026, 12, 31)), unsorted]),
    ("Stromrechnung November 2025", [types("invoice"), dated(date(2025, 11, 1), date(2025, 11, 30)), no_partner]),
    ("wie viel Strom habe ich verbraucht", [no_filters, meaning]),
    ("Fotos vom Urlaub am Meer", [no_filters, meaning]),
    ("Verträge mit der Allianz", [partner("Allianz"), types("contract"), no_date]),
    ("Rechnungen über 100 Euro", [types("invoice"), at_least(100), no_partner]),
    ("letzter Arztbrief", [newest, no_date, meaning]),
    ("Garantie Waschmaschine", [no_date, no_partner, meaning]),
    ("Kampfsport Anmeldung", [no_partner, no_date, meaning]),
    ("Steuerbescheid", [types("notice"), no_date, no_partner]),
    ("Dokumente im Ordner Auto Versicherung", [in_folder(INSURANCE), no_partner]),
    ("invoices from Stadtwerke Köln due in January 2027", [
        partner("Stadtwerke"), types("invoice"), due(date(2027, 1, 1), date(2027, 1, 31)),
    ]),
    ("invoices last mnth", [types("invoice"), dated(date(2026, 11, 1), date(2026, 11, 30))]),
    ("Rechnung März 2024", [types("invoice"), dated(date(2024, 3, 1), date(2024, 3, 31))]),
    ("2025", [dated(date(2025, 1, 1), date(2025, 12, 31)), no_type, no_partner]),
    ("Belege aus dem Oktober", [dated(date(2026, 10, 1), date(2026, 10, 31)), no_partner]),
    ("was hat die Reparatur am Golf gekostet", [no_date, no_partner, meaning]),
]


@pytest.fixture(scope="module")
def models() -> OllamaClient:
    client = OllamaClient(SETTINGS.model_url)
    # Loading the model is not part of a query's time.
    planner.interpret(client, SETTINGS.search_model, "Rechnung", VOCABULARY, TODAY)
    return client


@pytest.mark.parametrize(("query", "checks"), CASES, ids=[query for query, _ in CASES])
def test_the_search_model_reads_the_query(models: OllamaClient, query: str, checks: list[Check]) -> None:
    started = time.monotonic()
    reading = planner.interpret(models, SETTINGS.search_model, query, VOCABULARY, TODAY)
    logger.warning(
        "%s: %.1f s for %r; suggests %s", SETTINGS.search_model, time.monotonic() - started, query,
        [item.model_dump(mode="json", exclude={"kind"}) for item in reading.suggested],
    )
    failed = [index for index, check in enumerate(checks) if not check(reading)]
    assert not failed, f"{query!r}: checks {failed} failed for {reading}"
