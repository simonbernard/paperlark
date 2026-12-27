"""The model's facts answers for documents and photos, and checks that turn them into storable facts."""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.languages import LANGUAGES
from paperlark.library.documents import valid_name
from paperlark.pipeline.facts.prompt import CORE_KEYS, DocumentType, FactsInput

MAX_TAGS = 5
KEY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"
# A currency sign or ISO code may surround an amount; nothing else may.
CURRENCY_MARKS = re.compile(r"^(?:[A-Z]{3}|[€$£¥₺]|RM|TL|Fr\.?)\s*|\s*(?:[A-Z]{3}|[€$£¥₺]|RM|TL|Fr\.?)$")
NUMBER = re.compile(r"^[-+]?\d+(?:[.,]\d+)*-?$")
# Templates copied from the prompt instead of filled in, e.g. "YYYY-MM-DD" or "<Partner>".
PLACEHOLDER = re.compile(
    r"\b(?:YYYY|JJJJ)\b|-?\b(?:MM|XX)-(?:DD|TT|XX)\b|<[^<>]*>|\{[^{}]*\}", re.IGNORECASE,
)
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
    # Amounts may be JSON numbers: forced to write them as strings, models garble
    # their first digit ("io62.43" for 1062.43).
    value: Annotated[str, Field(min_length=1, max_length=500)] | int | float

    def text(self) -> str:
        if isinstance(self.value, float):
            if not math.isfinite(self.value):
                raise ValueError(f"The value of {self.key} is not a finite number")
            return format(Decimal(repr(self.value)).normalize(), "f")
        return str(self.value)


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


def parse_number(value: str) -> Decimal | None:
    """A number as documents write it: 1.062,43 or 1,062.43 or 1062.43, with an optional
    currency sign or code and a leading or trailing minus; None for anything else."""
    text = value.replace("\u00a0", " ").strip()
    for _ in range(2):
        text = CURRENCY_MARKS.sub("", text).strip()
    text = text.replace(" ", "").replace("'", "")
    if not NUMBER.match(text):
        return None
    negative = text.startswith("-") or text.endswith("-")
    digits = text.strip("+-")
    separators = [char for char in digits if char in ".,"]
    if separators:
        last = max(digits.rfind("."), digits.rfind(","))
        decimals = digits[last + 1:]
        # One kind of separator before exactly three digits groups thousands: 1.062 or 1,062,500.
        if len(set(separators)) == 1 and (len(separators) > 1 or len(decimals) == 3):
            if any(len(group) != 3 for group in re.split(r"[.,]", digits)[1:]):
                return None
            digits = re.sub(r"[.,]", "", digits)
        else:
            whole = re.sub(r"[.,]", "", digits[:last])
            digits = f"{whole}.{decimals}"
    number = Decimal(digits)
    return -number if negative else number


def typed_attribute(key: str, value: str, value_type: str) -> dict[str, object]:
    attribute: dict[str, object] = {"key": key, "value": value, "value_date": None, "value_number": None}
    if value_type == "date":
        attribute["value_date"] = parse_date(value)
    elif value_type == "number":
        number = parse_number(value)
        attribute["value_number"] = str(number) if number is not None else None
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
    facts: FactsInput, answer: FactsAnswer, lenient: bool = False,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Attributes with known or newly described keys, and the new keys they use.

    A number or date attribute that cannot be read rejects the answer;
    `lenient` drops it instead, for the last attempt. A date is never replaced
    by another one, such as the upload day.
    """
    known = {key.key: key.value_type for key in facts.keys}
    described = {
        item.key: item for item in answer.new_keys
        if item.key not in known and item.key not in CORE_KEYS
    }
    attributes: list[dict[str, object]] = []
    new_keys: list[dict[str, object]] = []
    for item in answer.attributes:
        value = clean(item.text())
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
        if value_type == "date" and attribute["value_date"] is None:
            if lenient:
                continue
            raise ValueError(f"The value of {item.key} is not a date; write it as YYYY-MM-DD")
        if value_type == "number":
            if attribute["value_number"] is None:
                if lenient:
                    continue
                # The key only: the value is document content and must not reach messages.
                raise ValueError(
                    f"The value of {item.key} is not a number; write digits only, e.g. 1234.56"
                )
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
    if "currency" in keys and not keys & {"gross_amount", "net_amount", "tax_amount"}:
        attributes = [item for item in attributes if item["key"] != "currency"]
    return attributes, new_keys


def tags_of(
    facts: FactsInput, answer: FactsAnswer, attributes: list[dict[str, object]] | None = None,
) -> list[str]:
    """The answer's tags in the tenant's spelling; with `attributes`, none that repeats a fact.

    Tags are shared with every later prompt of the tenant: a partner or a year
    as a tag would reach unrelated documents as a "frequent tag".
    """
    existing = {tag.lower(): tag for tag in facts.tags}
    taken = set()
    for item in attributes or ():
        taken.add(str(item["value"]).casefold())
        if item["value_date"]:
            taken.add(str(item["value_date"])[:4])
    tags: list[str] = []
    for raw in answer.tags:
        # Small models often write tags as identifiers such as "house_building".
        tag = clean(raw.replace("_", " "))[:60].strip()
        tag = existing.get(tag.lower(), tag)
        if tag and tag.lower() not in {item.lower() for item in tags} and tag.casefold() not in taken:
            tags.append(tag)
    return tags[:MAX_TAGS]


def portable(name: str) -> str:
    """A name every system the files sync to accepts: numbers such as INV/2023/03/0008
    keep their parts, but characters Windows, macOS, or Linux reserve become hyphens,
    control characters go, and so do the trailing dots and spaces Windows drops."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    name = re.sub(r'\s*[/\\:*?"<>|]+(?:\s*[/\\:*?"<>|]+)*\s*', "-", name)
    return clean(name).strip(" -").rstrip(" .-")


def filename_of(facts: FactsInput, answer: DocumentFactsAnswer, lenient: bool = False) -> str:
    """The proposed name with the content's extension; only documents in the inbox use it.

    A placeholder such as "YYYY-MM-DD" rejects the answer; `lenient` removes it.
    """
    filename = clean(answer.filename)
    if PLACEHOLDER.search(filename):
        if not lenient:
            raise ValueError(
                "The file name contains a placeholder; fill in real values or leave the part out"
            )
        filename = clean(PLACEHOLDER.sub(" ", filename)).strip(" -_.,")
    # The date comes from the facts at registration, never from the model's name.
    filename = re.sub(r"^\d{4}-\d{2}-\d{2}(?:[\s_.-]+|$)", "", portable(filename))
    if facts.extension and filename.lower().endswith(facts.extension.lower()):
        filename = filename[: -len(facts.extension)].rstrip()
    filename += facts.extension
    if not filename.strip() or not valid_name(filename) or filename == facts.extension:
        raise ValueError("Model proposed an invalid file name")
    return filename


def validate_document_answer(
    facts: FactsInput, answer: DocumentFactsAnswer, lenient: bool = False,
) -> dict[str, Any]:
    """Check a document answer and normalize it into storable facts.

    `lenient` repairs what a last attempt can do without: unreadable numbers
    are dropped, placeholders removed from the file name.
    """
    attributes, new_keys = further_attributes(facts, answer, lenient)
    attributes = core_attributes(answer) + attributes
    return {
        "filename": filename_of(facts, answer, lenient),
        "attributes": attributes,
        "new_keys": new_keys,
        "tags": tags_of(facts, answer, attributes),
    }


def validate_photo_answer(
    facts: FactsInput, answer: PhotoFactsAnswer, lenient: bool = False,
) -> dict[str, Any]:
    """Check a photo answer: attributes and tags, no name, document type, or date."""
    attributes, new_keys = further_attributes(facts, answer, lenient)
    return {
        "filename": None, "attributes": attributes, "new_keys": new_keys,
        "tags": tags_of(facts, answer),
    }
