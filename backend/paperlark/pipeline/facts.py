from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from string import Template
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.languages import LANGUAGE_NAMES, LANGUAGES
from paperlark.pipeline.ingest import PipelineContext, StepResult
from paperlark.pipeline.llm import generate_json

STEP = "extract_facts"
PROMPT_VERSION = 4
PROMPT = Template((Path(__file__).parent / "prompts" / "facts.md").read_text(encoding="utf-8"))
MAX_TEXT_CHARACTERS = 12_000
MAX_TAGS = 5
INVALID_NAME = re.compile(r"[/\\\x00-\x1f\x7f]")
KEY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"
NUMBER = re.compile(r"^-?\d+(?:[.,]\d+)?$")

# Must match the CHECK constraint in migration 20261222_0006.
DocumentType = Literal[
    "invoice", "credit_note", "receipt", "order", "order_confirmation", "quote",
    "delivery_note", "contract", "statement", "payslip", "notice", "letter",
    "certificate", "application", "manual", "report", "photo", "other",
]
DOCUMENT_TYPES: tuple[str, ...] = get_args(DocumentType)
# Attributes the model answers in their own required fields; see migration 20261222_0008.
CORE_KEYS = {"document_type": "text", "document_date": "date"}
CURRENCY = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class Partner:
    id: UUID
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class AttributeKey:
    key: str
    value_type: str
    description: str


@dataclass(frozen=True)
class FactsInput:
    """Everything step 6 reads from the database for one upload."""

    language: str
    profile: str
    kind: str | None
    pages: tuple[dict[str, Any], ...]
    partners: tuple[Partner, ...]
    keys: tuple[AttributeKey, ...]
    tags: tuple[str, ...]
    original_filename: str
    uploaded_at: datetime
    extension: str
    captured_at: str | None = None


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


class FactsAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    partner_id: str | None
    new_partner_name: str | None = Field(max_length=255)
    document_type: DocumentType
    document_date: str | None = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    attributes: list[Attribute] = Field(max_length=20)
    new_keys: list[NewKey] = Field(max_length=5)
    tags: list[str] = Field(max_length=MAX_TAGS)
    filename: str = Field(min_length=1, max_length=200)


def clean(value: str) -> str:
    return " ".join(value.split())


def valid_name(name: str) -> bool:
    return (
        1 <= len(name.strip()) <= 255
        and INVALID_NAME.search(name) is None
        and name not in {".", ".."}
    )


def render_text(pages: tuple[dict[str, Any], ...]) -> str:
    parts = []
    for page in pages:
        part = f"[Page {page['page']}]\n{page['text']}" if len(pages) > 1 else str(page["text"])
        if page.get("description"):
            part += f"\n[Image description: {page['description']}]"
        parts.append(part)
    text = "\n\n".join(parts).strip() or "(no readable text)"
    if len(text) > MAX_TEXT_CHARACTERS:
        text = text[:MAX_TEXT_CHARACTERS] + "\n[... text truncated]"
    return text


def render_prompt(facts: FactsInput) -> str:
    partners = "\n".join(
        f'- id {partner.id} | "{partner.name}"'
        + (" | also: " + ", ".join(f'"{alias}"' for alias in partner.aliases) if partner.aliases else "")
        for partner in facts.partners
    ) or "(none yet)"
    keys = "\n".join(f"- {key.key} ({key.value_type}): {key.description}" for key in facts.keys)
    return PROMPT.substitute(
        languages=", ".join(f"{code} ({LANGUAGE_NAMES[code]})" for code in LANGUAGES),
        document_types=", ".join(DOCUMENT_TYPES),
        language_name=LANGUAGE_NAMES[facts.language],
        upload_date=facts.uploaded_at.date().isoformat(),
        profile=facts.profile.strip() or "(not provided)",
        partners=partners,
        keys=keys or "(none yet)",
        tags=", ".join(f'"{tag}"' for tag in facts.tags) or "(none yet)",
        kind=facts.kind,
        original_filename=facts.original_filename,
        text=render_text(facts.pages),
    )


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


def photo_filename(facts: FactsInput, taken: date) -> str:
    filename = facts.original_filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    return filename if valid_name(filename) else f"{taken.isoformat()}{facts.extension}"


def photo_date(facts: FactsInput) -> date:
    if facts.captured_at:
        try:
            return datetime.strptime(facts.captured_at, "%Y:%m:%d %H:%M:%S").date()
        except ValueError:
            pass
    return facts.uploaded_at.date()


def validate_answer(facts: FactsInput, answer: FactsAnswer) -> dict[str, object]:
    """Check a model answer and normalize it into storable facts."""
    partners = {partner.id: partner for partner in facts.partners}
    partner_id: UUID | None = None
    new_partner: str | None = None
    if answer.partner_id is not None:
        try:
            partner_id = UUID(answer.partner_id)
        except ValueError:
            raise ValueError("Model chose a partner ID that does not exist") from None
        if partner_id not in partners:
            raise ValueError("Model chose a partner ID that does not exist")
    elif answer.new_partner_name and answer.new_partner_name.strip():
        name = clean(answer.new_partner_name)
        if not valid_name(name):
            raise ValueError("Model proposed an invalid partner name")
        # A "new" partner that already exists under this name or an alias is reused.
        partner_id = next((
            partner.id for partner in facts.partners
            if name.lower() in {partner.name.lower(), *(alias.lower() for alias in partner.aliases)}
        ), None)
        new_partner = None if partner_id is not None else name
    partner_name = partners[partner_id].name if partner_id is not None else new_partner

    is_photo = facts.kind == "photo"
    document_type = "photo" if is_photo else answer.document_type
    if not is_photo and document_type == "photo":
        document_type = "other"
    document_date = None
    if answer.document_date is not None:
        try:
            document_date = date.fromisoformat(answer.document_date).isoformat()
        except ValueError:
            raise ValueError("Model returned an invalid document date") from None
    if is_photo:
        document_date = photo_date(facts).isoformat()

    attributes: list[dict[str, object]] = [
        typed_attribute(key, value, CORE_KEYS[key])
        for key, value in (
            ("document_type", document_type), ("document_date", document_date),
        )
        if value is not None
    ]
    known = {key.key: key.value_type for key in facts.keys}
    described = {
        item.key: item for item in answer.new_keys
        if item.key not in known and item.key not in CORE_KEYS
    }
    used_new_keys: list[dict[str, object]] = []
    for item in answer.attributes:
        value = clean(item.value)
        if (
            not value or item.key in CORE_KEYS
            or any(existing["key"] == item.key for existing in attributes)
        ):
            continue
        if item.key in known:
            value_type = known[item.key]
        elif item.key in described:
            new_key = described[item.key]
            value_type = new_key.value_type
            labels = {language: clean(getattr(new_key.labels, language)) for language in LANGUAGES}
            if not all(labels.values()):
                raise ValueError("Model proposed an attribute key without labels")
            used_new_keys.append({
                "key": item.key, "value_type": value_type,
                "description": clean(new_key.description), "labels": labels,
            })
        else:
            # An undescribed key cannot join the shared vocabulary.
            continue
        attribute = typed_attribute(item.key, value, value_type)
        if value_type == "number" and attribute["value_number"] is not None:
            number = Decimal(str(attribute["value_number"]))
            if not number.is_finite() or abs(number) >= Decimal("1e12"):
                continue
        if item.key == "currency":
            if not CURRENCY.match(value.upper()):
                continue
            attribute["value"] = value.upper()
        attributes.append(attribute)
    # An amount without a currency cannot be compared with others.
    keys = {str(item["key"]) for item in attributes}
    if "currency" in keys and "amount" not in keys:
        attributes = [item for item in attributes if item["key"] != "currency"]

    existing_tags = {tag.lower(): tag for tag in facts.tags}
    tags: list[str] = []
    for raw in answer.tags:
        # Small models often write tags as identifiers such as "house_building".
        tag = clean(raw.replace("_", " "))[:60].strip()
        tag = existing_tags.get(tag.lower(), tag)
        if tag and tag.lower() not in {item.lower() for item in tags}:
            tags.append(tag)

    if is_photo:
        filename = photo_filename(facts, photo_date(facts))
    else:
        filename = clean(answer.filename)
        if filename.lower().endswith(facts.extension.lower()):
            filename = filename[: -len(facts.extension)].rstrip()
        filename += facts.extension
    if not valid_name(filename):
        raise ValueError("Model proposed an invalid file name")

    return {
        "partner_id": str(partner_id) if partner_id is not None else None,
        "new_partner_name": new_partner,
        "partner_name": partner_name,
        "filename": filename,
        "attributes": attributes,
        "new_keys": used_new_keys,
        "tags": tags[:MAX_TAGS],
    }


def extract(context: PipelineContext) -> StepResult:
    facts, settings = context.facts_input, context.settings
    if facts is None or settings is None:
        raise ValueError("Facts input and settings are required")
    if facts.kind is None:
        raise ValueError("Run extract_content before extracting facts")
    prompt = render_prompt(facts)
    answer = generate_json(settings, settings.text_model, prompt, FactsAnswer)
    try:
        result = validate_answer(facts, answer)
    except ValueError as exc:
        # One retry that tells the model why its answer was rejected.
        retry = (
            f"{prompt}\n\n## Previous answer rejected\n\n{exc}. "
            "Answer again and follow all rules above."
        )
        answer = generate_json(settings, settings.text_model, retry, FactsAnswer)
        result = validate_answer(facts, answer)
    return StepResult(
        STEP, "succeeded", kind="photo" if facts.kind == "photo" else "document", facts=result,
        model=settings.text_model, prompt_version=PROMPT_VERSION,
    )
