"""The model's facts answers for documents and photos, and checks that turn them into storable facts."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.languages import LANGUAGES
from paperlark.library.documents import valid_name
from paperlark.pipeline.facts.prompt import CORE_KEYS, DocumentType, FactsInput

MAX_TAGS = 5
KEY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"
NUMBER = re.compile(r"^-?\d+(?:[.,]\d+)?$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
MAX_NUMBER = Decimal("1e12")


class Labels(BaseModel):
    model_config = ConfigDict(extra="forbid")
    de: str = Field(min_length=1, max_length=60)
    en: str = Field(min_length=1, max_length=60)


assert tuple(Labels.model_fields) == LANGUAGES


class NewKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=KEY_PATTERN)
    value_type: Literal["text", "date", "number"]
    description: str = Field(min_length=1, max_length=300)
    labels: Labels


class Attribute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=KEY_PATTERN)
    value: str = Field(min_length=1, max_length=500)


class DocumentFactsAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_type: DocumentType
    document_date: str | None = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    attributes: list[Attribute] = Field(max_length=20)
    new_keys: list[NewKey] = Field(max_length=5)
    tags: list[str] = Field(max_length=MAX_TAGS)
    filename: str = Field(min_length=1, max_length=200)


class PhotoFactsAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attributes: list[Attribute] = Field(max_length=20)
    new_keys: list[NewKey] = Field(max_length=5)
    # Tags are what finds a photo again; at least one is required.
    tags: list[str] = Field(min_length=1, max_length=MAX_TAGS)


FactsAnswer = DocumentFactsAnswer | PhotoFactsAnswer


def clean(value: str) -> str:
    return " ".join(value.split())


def parse_date(value: str) -> str | None:
    for pattern in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            continue
    return None


def typed_attribute(key: str, value: str, value_type: str) -> dict[str, object]:
    attribute: dict[str, object] = {"key": key, "value": value, "value_date": None, "value_number": None}
    if value_type == "date":
        attribute["value_date"] = parse_date(value)
    elif value_type == "number" and NUMBER.match(value.replace(" ", "")):
        attribute["value_number"] = str(Decimal(value.replace(" ", "").replace(",", ".")))
    return attribute


def core_attributes(answer: DocumentFactsAnswer) -> list[dict[str, object]]:
    """Document type and the date the document states."""
    document_date = None
    if answer.document_date is not None:
        try:
            document_date = date.fromisoformat(answer.document_date).isoformat()
        except ValueError:
            raise ValueError("Model returned an invalid document date") from None
    return [
        typed_attribute(key, value, CORE_KEYS[key])
        for key, value in (("document_type", answer.document_type), ("document_date", document_date))
        if value is not None
    ]


def further_attributes(
    facts: FactsInput, answer: FactsAnswer,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Attributes with known or newly described keys, and the new keys they use."""
    known = {key.key: key.value_type for key in facts.keys}
    described = {
        item.key: item for item in answer.new_keys
        if item.key not in known and item.key not in CORE_KEYS
    }
    attributes: list[dict[str, object]] = []
    new_keys: list[dict[str, object]] = []
    for item in answer.attributes:
        value = clean(item.value)
        if not value or item.key in CORE_KEYS or any(a["key"] == item.key for a in attributes):
            continue
        if item.key in known:
            value_type = known[item.key]
        elif item.key in described:
            new_key = described[item.key]
            value_type = new_key.value_type
            labels = {language: clean(getattr(new_key.labels, language)) for language in LANGUAGES}
            if not all(labels.values()):
                raise ValueError("Model proposed an attribute key without labels")
            new_keys.append({
                "key": item.key, "value_type": value_type,
                "description": clean(new_key.description), "labels": labels,
            })
        else:
            # An undescribed key cannot join the shared vocabulary.
            continue
        attribute = typed_attribute(item.key, value, value_type)
        if value_type == "number" and attribute["value_number"] is not None:
            number = Decimal(str(attribute["value_number"]))
            if not number.is_finite() or abs(number) >= MAX_NUMBER:
                continue
        if item.key == "currency":
            if not CURRENCY.match(value.upper()):
                continue
            attribute["value"] = value.upper()
        attributes.append(attribute)
    # A currency without an amount cannot be compared with others.
    keys = {str(item["key"]) for item in attributes}
    if "currency" in keys and "amount" not in keys:
        attributes = [item for item in attributes if item["key"] != "currency"]
    return attributes, new_keys


def tags_of(facts: FactsInput, answer: FactsAnswer) -> list[str]:
    existing = {tag.lower(): tag for tag in facts.tags}
    tags: list[str] = []
    for raw in answer.tags:
        # Small models often write tags as identifiers such as "house_building".
        tag = clean(raw.replace("_", " "))[:60].strip()
        tag = existing.get(tag.lower(), tag)
        if tag and tag.lower() not in {item.lower() for item in tags}:
            tags.append(tag)
    return tags[:MAX_TAGS]


def filename_of(facts: FactsInput, answer: DocumentFactsAnswer) -> str:
    """The proposed name with the content's extension; only documents in the inbox use it."""
    filename = clean(answer.filename)
    if facts.extension and filename.lower().endswith(facts.extension.lower()):
        filename = filename[: -len(facts.extension)].rstrip()
    filename += facts.extension
    if not filename.strip() or not valid_name(filename) or filename == facts.extension:
        raise ValueError("Model proposed an invalid file name")
    return filename


def validate_document_answer(facts: FactsInput, answer: DocumentFactsAnswer) -> dict[str, Any]:
    """Check a document answer and normalize it into storable facts."""
    attributes, new_keys = further_attributes(facts, answer)
    return {
        "filename": filename_of(facts, answer),
        "attributes": core_attributes(answer) + attributes,
        "new_keys": new_keys,
        "tags": tags_of(facts, answer),
    }


def validate_photo_answer(facts: FactsInput, answer: PhotoFactsAnswer) -> dict[str, Any]:
    """Check a photo answer: attributes and tags, no name, document type, or date."""
    attributes, new_keys = further_attributes(facts, answer)
    return {
        "filename": None, "attributes": attributes, "new_keys": new_keys,
        "tags": tags_of(facts, answer),
    }
