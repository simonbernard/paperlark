"""The search model reads a natural-language query into a search plan.

The model answers in a flat schema that small models fill reliably: conditions
for what the query states, suggestions for what its topic hints at. `resolve`
checks both against the vocabulary and drops what names nothing known. A
condition naming a partner, tag, or folder the query does not mention becomes a
suggestion, as does every tag: as a hard filter it would hide what the user is
looking for. The
model never sees documents and never writes SQL.
"""

from __future__ import annotations

import calendar
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from string import Template
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from paperlark.core.languages import LANGUAGE_NAMES
from paperlark.core.models import ModelClient
from paperlark.pipeline.facts.prompt import DOCUMENT_TYPE_HINTS, DOCUMENT_TYPES
from paperlark.search import rules
from paperlark.search.plan import (
    MAX_FILTERS, MAX_SUGGESTED, DateAttribute, DateRange, DocumentTypes, Filter, InFolder, InLibrary,
    NumberAttribute, SearchPlan, Tag, TextAttribute,
)
from paperlark.search.vocabulary import Vocabulary

PROMPT = Template((Path(__file__).parent / "prompts" / "search_plan.md").read_text(encoding="utf-8"))
MAX_TOKENS = 1000
# "die letzte Rechnung" asks for the newest, "vom letzten Jahr" for a time span; models confuse them.
PERIOD = r"(?!\s+(?:jahr|jahres|monat|monats|woche|quartal|year|month|week|quarter)s?\b)"
ASKS_FOR = {
    "newest": re.compile(r"\b(?:letzte[nrs]?|neueste[nrs]?|jüngste[nrs]?|aktuellste[nrs]?|latest|newest|recent)\b" + PERIOD, re.IGNORECASE),
    "oldest": re.compile(r"\b(?:erste[nrs]?|älteste[nrs]?|first|oldest|earliest)\b" + PERIOD, re.IGNORECASE),
}
LIBRARIES = {
    "documents": "documents", "dokumente": "documents", "docs": "documents",
    "photos": "photos", "fotos": "photos", "bilder": "photos", "media": "photos", "medien": "photos",
}


# Models write amounts and years as JSON numbers; forced to write a string there, they get stuck.
Scalar = str | int | float | None


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str = Field(max_length=60)
    value: Scalar = None
    min: Scalar = None
    max: Scalar = None

    @field_validator("value", "min", "max", mode="after")
    @classmethod
    def as_text(cls, value: Scalar) -> str | None:
        if value is None:
            return None
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("not a finite number")
        text = format(value, "f").rstrip("0").rstrip(".") if isinstance(value, float) else str(value)
        if len(text) > 200:
            raise ValueError("too long")
        return text


class PlanAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conditions: list[Condition] = Field(max_length=MAX_FILTERS)
    suggestions: list[Condition] = Field(max_length=MAX_SUGGESTED)
    words: str = Field(max_length=500)
    meaning: str = Field(max_length=500)
    sort: Literal["relevance", "newest", "oldest"]


@dataclass(frozen=True)
class Reading:
    filters: list[Filter]
    suggested: list[Filter]
    words: str
    meaning: str
    sort: Literal["relevance", "newest", "oldest"]
    # Conditions that named nothing known, as "field" or "field=value", for the response.
    dropped: list[str]


ISO_PERIOD = re.compile(r"((?:19|20)\d{2})(?:-(\d{2})(?:-(\d{2}))?)?")


def period(text: str) -> tuple[date, date] | None:
    """The days a year (2024), month (2024-03), or day (2024-03-15) covers, as the model writes them."""
    match = ISO_PERIOD.fullmatch(text.strip())
    if match is None:
        return None
    year = int(match.group(1))
    try:
        if match.group(3):
            day = date(year, int(match.group(2)), int(match.group(3)))
            return day, day
        if match.group(2):
            month = int(match.group(2))
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    except ValueError:
        return None
    return date(year, 1, 1), date(year, 12, 31)


def number(text: str) -> Decimal | None:
    """1234, 1234.5, 1.234,56, or 1,234.56; the last separator before one or two digits is the decimal mark."""
    match = re.fullmatch(r"(\d+(?:[.,]\d+)*?)(?:([.,])(\d{1,2}))?", text.strip())
    if match is None:
        return None
    whole = re.sub(r"[.,]", "", match.group(1))
    try:
        return Decimal(whole + ("." + match.group(3) if match.group(3) else ""))
    except InvalidOperation:
        return None


def unique(filters: list[Filter]) -> list[Filter]:
    seen: list[Filter] = []
    for item in filters:
        if item not in seen:
            seen.append(item)
    return seen


def reference_dates(today: date) -> str:
    """The spans relative times usually mean; models miscount "last month" from a date alone."""
    last_month = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    return (
        f"this month is {today:%Y-%m}, last month {last_month:%Y-%m}, "
        f"this year {today.year}, last year {today.year - 1}"
    )


def render_prompt(query: str, vocabulary: Vocabulary, today: date) -> str:
    keys = "\n".join(
        f"- {key.key} ({key.value_type}): {key.description}"
        for key in vocabulary.keys.values() if key.key != "document_type"
    )
    return PROMPT.substitute(
        today=today.isoformat(),
        calendar=reference_dates(today),
        language_name=LANGUAGE_NAMES.get(vocabulary.language, "English"),
        document_types="\n".join(f"- {name}: {hint}" for name, hint in DOCUMENT_TYPE_HINTS.items()),
        keys=keys or "(none)",
        folders="\n".join(f"- {folder.path}" for folder in vocabulary.folders) or "(none)",
        tags=", ".join(f'"{tag}"' for tag in vocabulary.tags) or "(none yet)",
        partners=", ".join(f'"{partner}"' for partner in vocabulary.partners) or "(none yet)",
        query=" ".join(query.split()),
    )


def day(text: str | None) -> date | None:
    if text is None or not text.strip():
        return None
    found = period(text)
    if found is None:
        raise ValueError("not a date")
    return found[0]


def last_day(text: str | None) -> date | None:
    """The end of the period an upper bound names: "2024" ends on 2024-12-31."""
    if text is None or not text.strip():
        return None
    found = period(text)
    if found is None:
        raise ValueError("not a date")
    return found[1]


def amount(text: str | None) -> Decimal | None:
    if text is None or not text.strip():
        return None
    value = number(text.strip().lstrip("+"))
    if value is None:
        raise ValueError("not a number")
    return value


def grounded(value: str, query: str) -> bool:
    """Whether the query names the value: a word of one contains a word of the other.

    Small models take partners, tags, or folders from the lists in the prompt
    when the query only touches their topic; as hard filters they would hide
    what the user is looking for.
    """
    asked = [word for word in re.findall(r"\w+", query.lower()) if len(word) >= 2]
    named = [word for word in re.findall(r"\w+", value.lower()) if len(word) >= 2]
    # Short names such as "BDO" or "AOK" count only as whole words; longer ones also
    # inside each other, so "Telekom" matches "Deutsche Telekom AG" and "Handyrechnung" "Handy".
    return any(
        a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)) for a in asked for b in named
    )


def applies(item: Filter, query: str) -> bool:
    """Whether a condition of the model is applied: a tag never is, a name only if the query mentions it.

    Tags describe topics loosely, so a document about portraits may lack the tag
    "portrait"; as a hard filter it would hide it. Other filters need no name.
    """
    if isinstance(item, Tag):
        return False
    if isinstance(item, TextAttribute):
        return grounded(item.value, query)
    if isinstance(item, InFolder):
        return grounded(item.path, query)
    return True


def condition_filter(condition: Condition, vocabulary: Vocabulary) -> Filter | None:
    name = condition.field.strip().lower()
    value = (condition.value or "").strip()
    try:
        if name == "document_type":
            types = [part.strip().lower() for part in value.split(",") if part.strip()]
            if not types or any(t not in DOCUMENT_TYPES for t in types):
                return None
            return DocumentTypes(values=types)  # type: ignore[arg-type]
        if name == "date":
            low, high = day(condition.min or value or None), last_day(condition.max or value or None)
            return DateRange(min=low, max=high)
        if name == "tag":
            return Tag(value=value) if value else None
        if name == "library":
            library = LIBRARIES.get(value.lower())
            return InLibrary(value=library) if library else None  # type: ignore[arg-type]
        if name == "folder":
            folder = vocabulary.folder_named(value)
            return InFolder(folder_id=folder.id, path=folder.path) if folder else None
        key = vocabulary.key_named(name)
        if key is None:
            return None
        if key.value_type == "date":
            low = day(condition.min or value or None)
            high = last_day(condition.max or value or None)
            return DateAttribute(key=key.key, min=low, max=high)
        if key.value_type == "number":
            low = amount(condition.min or value or None)
            high = amount(condition.max or value or None)
            return NumberAttribute(key=key.key, min=low, max=high)
        return TextAttribute(key=key.key, value=value) if value else None
    except (ValueError, ValidationError):
        return None


def resolve(answer: PlanAnswer, vocabulary: Vocabulary, query: str) -> Reading:
    filters: list[Filter] = []
    suggested: list[Filter] = []
    dropped: list[str] = []
    for condition in answer.conditions:
        found = condition_filter(condition, vocabulary)
        if found is None:
            dropped.append(condition.field + (f"={condition.value}" if condition.value else ""))
        elif applies(found, query):
            filters.append(found)
        else:
            suggested.append(found)
    # A suggestion the model gets wrong costs nothing; it is left out without notice.
    suggested += [found for condition in answer.suggestions if (found := condition_filter(condition, vocabulary))]
    filters = unique(filters)
    return Reading(
        filters=filters,
        suggested=[item for item in unique(suggested) if item not in filters][:MAX_SUGGESTED],
        words=" ".join(answer.words.split()),
        meaning=" ".join(answer.meaning.split()),
        # A date order only where the query asks for it.
        sort=answer.sort if answer.sort == "relevance" or ASKS_FOR[answer.sort].search(query) else "relevance",
        dropped=dropped,
    )


def interpret(
    models: ModelClient, model: str, query: str, vocabulary: Vocabulary, today: date,
) -> Reading:
    answer = models.generate_json(
        model, render_prompt(query, vocabulary, today), PlanAnswer, max_tokens=MAX_TOKENS,
    )
    return resolve(answer, vocabulary, query)


def combine(parsed: rules.Parsed, reading: Reading) -> SearchPlan:
    """The model's reading of the query, plus the exact phrases the user quoted."""
    return SearchPlan(
        filters=(filters := reading.filters[:MAX_FILTERS]),
        suggested=[item for item in reading.suggested if item not in filters],
        exact=parsed.exact[:rules.MAX_EXACT],
        text=reading.words,
        semantic=reading.meaning,
        sort=reading.sort,
    )
