"""Step 6: partner, attributes, tags, and a file name from the text, by a text model."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any, Literal, get_args
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.languages import LANGUAGE_NAMES, LANGUAGES
from paperlark.pipeline.step import Step, StepContext, Summary
from paperlark.pipeline.store import Row, load_pages, require_content
from paperlark.pipeline.types import Kind, Page, StepRun

PROMPT_VERSION = 5
PROMPT = Template(
    (Path(__file__).parent.parent / "prompts" / "facts.md").read_text(encoding="utf-8")
)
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
    kind: Kind | None
    pages: tuple[Page, ...]
    partners: tuple[Partner, ...]
    keys: tuple[AttributeKey, ...]
    tags: tuple[str, ...]
    original_filename: str
    uploaded_at: datetime
    extension: str
    captured_at: datetime | None = None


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


def render_text(pages: tuple[Page, ...]) -> str:
    parts = []
    for page in pages:
        part = f"[Page {page.page}]\n{page.text}" if len(pages) > 1 else page.text
        if page.description:
            part += f"\n[Image description: {page.description}]"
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


LEADING_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\s*")


def photo_filename(facts: FactsInput, taken: date, description: str) -> str:
    """Capture date and a short description, e.g. "2024-08-14 Wanderung Allgäu.jpg"."""
    detail = LEADING_DATE.sub("", clean(description))
    if facts.extension and detail.lower().endswith(facts.extension.lower()):
        detail = detail[: -len(facts.extension)].rstrip()
    filename = f"{taken.isoformat()} {detail}".strip() + facts.extension
    return filename if valid_name(filename) else f"{taken.isoformat()}{facts.extension}"


def photo_date(facts: FactsInput) -> date:
    return (facts.captured_at or facts.uploaded_at).date()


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
        filename = photo_filename(facts, photo_date(facts), answer.filename)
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




def ask_model(context: StepContext, facts: FactsInput) -> dict[str, object]:
    """One text-model call, and one retry that tells the model why its answer was rejected."""
    model = context.settings.text_model
    prompt = render_prompt(facts)
    answer = context.models.generate_json(model, prompt, FactsAnswer)
    try:
        return validate_answer(facts, answer)
    except ValueError as exc:
        retry = (
            f"{prompt}\n\n## Previous answer rejected\n\n{exc}. "
            "Answer again and follow all rules above."
        )
        return validate_answer(facts, context.models.generate_json(model, retry, FactsAnswer))


def load_input(connection: Connection[Row], upload_id: UUID) -> FactsInput:
    settings = connection.execute("SELECT language, profile FROM settings").fetchone()
    upload = connection.execute(
        """
        SELECT u.original_filename, u.created_at, c.kind, c.archive_path, c.captured_at
        FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
        WHERE u.id = %s
        """,
        (upload_id,),
    ).fetchone()
    if upload is None:
        raise ValueError("Extracting facts requires a stored original")
    if upload["kind"] is None:
        raise ValueError("Run extract_content before extracting facts")
    partners = connection.execute(
        "SELECT id, name, aliases FROM partners ORDER BY lower(name) LIMIT 500"
    ).fetchall()
    keys = connection.execute(
        """
        SELECT key, value_type, description FROM attribute_keys
        WHERE NOT key = ANY(%s) ORDER BY builtin DESC, key
        """,
        (list(CORE_KEYS),),
    ).fetchall()
    tags = connection.execute(
        "SELECT tag FROM content_tags GROUP BY tag ORDER BY count(*) DESC, tag LIMIT 100"
    ).fetchall()
    return FactsInput(
        language=settings["language"] if settings else "de",
        profile=settings["profile"] if settings else "",
        kind=upload["kind"],
        pages=load_pages(connection, upload_id),
        partners=tuple(Partner(row["id"], row["name"], tuple(row["aliases"])) for row in partners),
        keys=tuple(AttributeKey(row["key"], row["value_type"], row["description"]) for row in keys),
        tags=tuple(row["tag"] for row in tags),
        original_filename=upload["original_filename"],
        uploaded_at=upload["created_at"],
        extension=PurePosixPath(upload["archive_path"]).suffix,
        captured_at=upload["captured_at"],
    )


def load_facts(connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
    """Partner, attributes, tags, and proposed file name of the upload's bytes."""
    content = connection.execute(
        """
        SELECT c.proposed_filename, p.id AS partner_id, p.name AS partner_name
        FROM uploads AS u
        JOIN contents AS c ON c.id = u.content_id
        LEFT JOIN partners AS p ON p.id = c.partner_id
        WHERE u.id = %s
        """,
        (upload_id,),
    ).fetchone()
    attributes = connection.execute(
        """
        SELECT a.key, a.value, a.value_date, a.value_number, a.source
        FROM uploads AS u JOIN content_attributes AS a ON a.content_id = u.content_id
        WHERE u.id = %s
        ORDER BY a.key = ANY(%s) DESC, a.key
        """,
        (upload_id, list(CORE_KEYS)),
    ).fetchall()
    tags = connection.execute(
        """
        SELECT t.tag FROM uploads AS u JOIN content_tags AS t ON t.content_id = u.content_id
        WHERE u.id = %s ORDER BY t.tag
        """,
        (upload_id,),
    ).fetchall()
    return {
        "partner_id": str(content["partner_id"]) if content and content["partner_id"] else None,
        "partner_name": content["partner_name"] if content else None,
        "filename": content["proposed_filename"] if content else None,
        "attributes": [
            {
                "key": item["key"], "value": item["value"], "source": item["source"],
                "value_date": item["value_date"].isoformat() if item["value_date"] else None,
                "value_number": str(item["value_number"]) if item["value_number"] is not None else None,
            }
            for item in attributes
        ],
        "tags": [item["tag"] for item in tags],
    }


def save_facts(connection: Connection[Row], content_id: UUID, facts: dict[str, Any]) -> UUID | None:
    """Store attributes and tags for the bytes and return the partner, creating it if new."""
    partner_id = UUID(facts["partner_id"]) if facts["partner_id"] else None
    if facts["new_partner_name"]:
        connection.execute(
            "INSERT INTO partners (id, name) VALUES (%s, %s) ON CONFLICT (lower(name)) DO NOTHING",
            (uuid4(), facts["new_partner_name"]),
        )
        partner = connection.execute(
            "SELECT id FROM partners WHERE lower(name) = lower(%s)", (facts["new_partner_name"],)
        ).fetchone()
        assert partner is not None
        partner_id = partner["id"]
    for key in facts["new_keys"]:
        connection.execute(
            """
            INSERT INTO attribute_keys (key, value_type, description, labels)
            VALUES (%s, %s, %s, %s) ON CONFLICT (key) DO NOTHING
            """,
            (key["key"], key["value_type"], key["description"], Jsonb(key["labels"])),
        )
    # User corrections survive a new extraction; model values are replaced.
    connection.execute(
        "DELETE FROM content_attributes WHERE content_id = %s AND source = 'model'", (content_id,),
    )
    connection.execute("DELETE FROM content_tags WHERE content_id = %s", (content_id,))
    with connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO content_attributes (content_id, key, value, value_date, value_number)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT (content_id, key) DO NOTHING
            """,
            [
                (content_id, item["key"], item["value"], item["value_date"], item["value_number"])
                for item in facts["attributes"]
            ],
        )
        cursor.executemany(
            "INSERT INTO content_tags (content_id, tag) VALUES (%s, %s)",
            [(content_id, tag) for tag in facts["tags"]],
        )
    return partner_id


@dataclass(frozen=True)
class Facts:
    kind: Kind
    values: dict[str, Any]


class FactsSummary(Summary):
    kind: Kind
    model: str
    prompt_version: int
    reused: bool


class ExtractFacts(Step[FactsInput, Facts]):
    name = "extract_facts"
    requires = ("extract_content",)
    failure = ("facts_extraction_failed", "Could not extract facts")
    detailed_errors = True
    content_scoped = True
    summary = FactsSummary

    def reuse(self, context: StepContext) -> StepRun | None:
        """Facts belong to the bytes; reuse them if the current model and prompt produced them."""
        with context.store.connection() as connection:
            row = connection.execute(
                """
                SELECT c.kind FROM uploads AS u JOIN contents AS c ON c.id = u.content_id
                WHERE u.id = %s AND c.kind IS NOT NULL AND c.proposed_filename IS NOT NULL
                    AND c.facts_model = %s AND c.facts_prompt_version = %s
                """,
                (context.upload.id, context.settings.text_model, PROMPT_VERSION),
            ).fetchone()
        if row is None:
            return None
        return self.succeeded(
            kind=row["kind"], model=context.settings.text_model, prompt_version=PROMPT_VERSION,
            reused=True,
        )

    def load(self, context: StepContext) -> FactsInput:
        with context.store.connection() as connection:
            return load_input(connection, context.upload.id)

    def run(self, context: StepContext, input: FactsInput) -> Facts:
        kind: Kind = "photo" if input.kind == "photo" else "document"
        return Facts(kind, ask_model(context, input))

    def save(self, connection: Connection[Row], context: StepContext, output: Facts) -> StepRun:
        content = require_content(connection, context.upload.id)
        partner_id = save_facts(connection, content.id, output.values)
        model = context.settings.text_model
        connection.execute(
            """
            UPDATE contents SET partner_id = %s, proposed_filename = %s, facts_model = %s,
                facts_prompt_version = %s, updated_at = now()
            WHERE id = %s
            """,
            (partner_id, output.values["filename"], model, PROMPT_VERSION, content.id),
        )
        return self.succeeded(
            kind=output.kind, model=model, prompt_version=PROMPT_VERSION, reused=False,
        )

    def view(self, connection: Connection[Row], upload_id: UUID) -> dict[str, Any]:
        return {"facts": load_facts(connection, upload_id)}
