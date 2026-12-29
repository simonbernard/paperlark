"""Compares embedding models for search: run with PAPERLARK_MODEL_TESTS=1.

    PAPERLARK_MODEL_TESTS=1 \\
    PAPERLARK_EMBEDDING_CANDIDATES=qwen3-embedding:0.6b,bge-m3,qwen3-embedding:4b \\
    scripts/test.sh -m model tests/test_embedding_models_live.py -s

Every candidate embeds the same small library: descriptions and facts in German,
like the pipeline writes them, and two documents. For each query it reports the
best relevant chunk, the best irrelevant one, and the margin between them; a
model that separates well has wide margins, so one cut-off works for all queries.
Models with more than 1024 dimensions are also measured cut to 1024 (Qwen3
embeddings are trained to be shortened), which is what the database column holds.
The test fails only if a candidate cannot be reached; the numbers are for reading.
"""

from __future__ import annotations

import math
import os
import time
from unittest.mock import patch

import pytest

from paperlark.core.config import Settings
from paperlark.core.embeddings import QUERY_INSTRUCTION
from paperlark.core.models import OllamaClient

pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(
        os.environ.get("PAPERLARK_MODEL_TESTS") != "1",
        reason="Model tests need PAPERLARK_MODEL_TESTS=1 and a running model server",
    ),
]

with patch.dict(os.environ, {"DATABASE_URL": os.environ.get("DATABASE_URL") or "unused"}):
    SETTINGS = Settings.from_env()

CANDIDATES = [
    name.strip()
    for name in os.environ.get("PAPERLARK_EMBEDDING_CANDIDATES", SETTINGS.embedding_model).split(",")
    if name.strip()
]
COLUMN = 1024

# What each model expects before a query; passages get no prefix.
QUERY_PREFIX = {
    "qwen3-embedding": QUERY_INSTRUCTION,
    "snowflake-arctic-embed2": "query: ",
}

LIBRARY = {
    "cat": [
        "Ein Foto zeigt eine Katze, die auf einem roten Sofa liegt und entspannt aussieht. Die Katze hat "
        "ein gemischtes Fell mit schwarzen, weißen und orangefarbenen Flecken. Im Hintergrund ist ein "
        "Fenster mit Jalousien zu sehen.",
        "Betreff: Katze auf rotem Sofa\nPerson: Katze\nSchlagwörter: Entspannung, Haustier, Innenraum",
    ],
    "bar": [
        "Ein Bild zeigt eine Frau, die hinter einer Bar steht und ein Getränk einschenkt. Sie trägt ein "
        "schwarzes T-Shirt mit weißer Aufschrift. Im Hintergrund stehen Flaschen in einem Regal.",
        "Betreff: Frau an der Bar\nPerson: Barkeeperin\nSchlagwörter: Gastronomie, Abend",
    ],
    "lighthouse": [
        "Ein rot-weißer Leuchtturm steht auf sandigen Hügeln. Am Fuß des Turms steht eine Person und "
        "schaut aufs Meer. Der Himmel ist bewölkt.",
        "Betreff: Leuchtturm\nOrt: sandige Hügel\nPerson: Person am Leuchtturm\nSchlagwörter: Küste, Urlaub",
    ],
    "highway": [
        "Das Bild zeigt eine Autobahn mit mehreren Fahrzeugen, die unter einer Brücke hindurchfahren. "
        "Im Hintergrund stehen viele Windkraftanlagen vor einem klaren blauen Himmel.",
        "Betreff: Autobahn mit Windkraftanlagen\nOrt: Windpark an der Autobahn\n"
        "Schlagwörter: Energieerzeugung, Natur, Verkehr",
    ],
    "coffee": [
        "Ein Foto zeigt eine Tasse Kaffee auf einem roten Unterteller auf einem Holztisch, daneben ein "
        "Löffel und ein Stück Kuchen.",
        "Betreff: Kaffee und Kuchen\nSchlagwörter: Café, Essen",
    ],
    "child": [
        "Ein Kind steht mit dem Rücken zur Kamera auf einem nassen Boden am Strand und blickt auf die "
        "Wellen. Es trägt eine gelbe Regenjacke.",
        "Betreff: Kind am Strand\nPerson: Kind\nSchlagwörter: Familie, Meer, Urlaub",
    ],
    "dog": [
        "Ein brauner Hund mit Halsband rennt über eine Wiese und trägt einen Stock im Maul.",
        "Betreff: Hund auf der Wiese\nPerson: Hund\nSchlagwörter: Haustier, Natur",
    ],
    "electricity": [
        "Stadtwerke Musterstadt GmbH Rechnung Nr. 2024-118 Rechnungsdatum 03.12.2024 Stromlieferung "
        "November 2024 Verbrauch 312 kWh Gesamtbetrag 84,20 EUR zahlbar bis 17.12.2024",
        "Partner: Stadtwerke Musterstadt GmbH\nBetreff: Stromrechnung November 2024\n"
        "Zusammenfassung: Abrechnung der Stromlieferung für November mit 312 kWh.\n"
        "Schlagwörter: Strom, Energie",
    ],
    "insurance": [
        "Allianz Versicherungs-AG Ihre Kfz-Haftpflichtversicherung Versicherungsschein Nr. 9001 für den "
        "VW Golf, Kennzeichen K-AB 123. Beitrag jährlich 480,00 EUR.",
        "Partner: Allianz Versicherungs-AG\nBetreff: Kfz-Versicherung Golf\n"
        "Zusammenfassung: Versicherungsschein der Kfz-Haftpflicht für den VW Golf.\nSchlagwörter: Auto, Versicherung",
    ],
}

# Query, the documents that should be found; every other document should not.
QUERIES = [
    ("frau", {"bar"}),
    ("Hund", {"dog"}),
    ("Katze", {"cat"}),
    ("windräder", {"highway"}),
    ("wind turbines", {"highway"}),
    ("Leuchtturm", {"lighthouse"}),
    ("Kind am Meer", {"child"}),
    ("Haustiere", {"cat", "dog"}),
    ("Stromverbrauch", {"electricity"}),
    ("Versicherung fürs Auto", {"insurance"}),
    ("invoice", {"electricity"}),
    ("Kaffee trinken", {"coffee"}),
]


def normalized(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / length for value in vector]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(normalized(a), normalized(b)))


def query_text(model: str, query: str) -> str:
    family = model.split(":")[0]
    return QUERY_PREFIX.get(family, "") + query


def evaluate(model: str, client: OllamaClient, dims: int | None) -> dict:
    """Per query the best relevant and irrelevant scores; per model the time to embed the library."""
    texts = [(name, text) for name, chunks in LIBRARY.items() for text in chunks]
    started = time.monotonic()
    passages = client.embed(model, [text for _name, text in texts])
    seconds = time.monotonic() - started
    queries = client.embed(model, [query_text(model, query) for query, _ in QUERIES])
    if dims is not None:
        passages = [vector[:dims] for vector in passages]
        queries = [vector[:dims] for vector in queries]
    rows = []
    for (query, relevant), vector in zip(QUERIES, queries):
        best: dict[str, float] = {}
        for (name, _text), passage in zip(texts, passages):
            best[name] = max(best.get(name, -1.0), cosine(vector, passage))
        hit = max(best[name] for name in relevant)
        miss_name = max((name for name in best if name not in relevant), key=best.__getitem__)
        rows.append((query, hit, best[miss_name], miss_name))
    return {"seconds": seconds, "dims": len(passages[0]), "rows": rows}


def test_compare_embedding_models() -> None:
    client = OllamaClient(SETTINGS.model_url)
    results = {}
    for model in CANDIDATES:
        full = evaluate(model, client, None)
        results[model] = full
        if full["dims"] > COLUMN:
            results[f"{model} @{COLUMN}"] = evaluate(model, client, COLUMN)

    lines = ["", f"{'query':24} " + " ".join(f"{name[:26]:>28}" for name in results)]
    for index, (query, _relevant) in enumerate(QUERIES):
        cells = []
        for result in results.values():
            _query, hit, miss, miss_name = result["rows"][index]
            flag = " " if hit > miss else "!"
            cells.append(f"{hit:.2f}/{miss:.2f} {hit - miss:+.2f}{flag}".rjust(28))
        lines.append(f"{query:24} " + " ".join(cells))
    lines.append("")
    for name, result in results.items():
        margins = [hit - miss for _q, hit, miss, _n in result["rows"]]
        wrong = [query for query, hit, miss, _n in result["rows"] if hit <= miss]
        # The cut-off would have to lie above every best wrong hit and below every right one.
        gap = min(hit for _q, hit, _m, _n in result["rows"]) - max(miss for _q, _h, miss, _n in result["rows"])
        lines.append(
            f"{name}: {result['dims']} dims, library embedded in {result['seconds']:.1f} s, "
            f"mean margin {sum(margins) / len(margins):+.3f}, smallest {min(margins):+.3f}, "
            f"one cut-off for all {'possible' if gap > 0 else f'impossible ({gap:+.3f})'}, "
            f"wrong first: {', '.join(wrong) or 'none'}"
        )
    print("\n".join(lines))
    assert results
