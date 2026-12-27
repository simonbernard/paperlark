"""The facts prompts for documents and photos, and everything they show the model."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Literal, get_args

from paperlark.core.languages import LANGUAGE_NAMES, LANGUAGES
from paperlark.pipeline.types import Page

PROMPTS = Path(__file__).parent.parent / "prompts"
# Raise when a prompt or its answer rules change; recorded with each analysis.
DOCUMENT_PROMPT_VERSION = 14
PHOTO_PROMPT_VERSION = 10
DOCUMENT_PROMPT = Template((PROMPTS / "document_facts.md").read_text(encoding="utf-8"))
PHOTO_PROMPT = Template((PROMPTS / "photo_facts.md").read_text(encoding="utf-8"))
MAX_TEXT_CHARACTERS = 12_000

DocumentType = Literal[
    "invoice", "credit_note", "receipt", "order", "order_confirmation", "quote",
    "delivery_note", "contract", "statement", "payslip", "notice", "letter",
    "certificate", "application", "manual", "report", "other",
]
DOCUMENT_TYPES: tuple[str, ...] = get_args(DocumentType)
# What each type means, for the model; telling look-alikes apart.
DOCUMENT_TYPE_HINTS: dict[str, str] = {
    "invoice": "a bill for goods or services, also a periodic settlement such as an annual utility bill",
    "credit_note": "a credit or refund, for example for a return or a correction",
    "receipt": "proof of a payment made on the spot, such as a till receipt",
    "order": "an order the owner placed",
    "order_confirmation": "a seller confirming an order; not yet a bill",
    "quote": "a price offer for specific goods or work, addressed to the owner",
    "delivery_note": "a list of delivered goods, usually without prices",
    "contract": "an agreement between parties, also an insurance policy or its terms",
    "statement": "an account statement listing transactions over a period, as from a bank",
    "payslip": "a salary or wage statement from an employer",
    "notice": "an official decision by an authority, such as a tax assessment",
    "letter": "correspondence that fits none of the other types",
    "certificate": "a confirmation of a qualification, attendance, or status, such as a school report",
    "application": "a form filled in to apply for something",
    "manual": "instructions for a product",
    "report": "findings of an expert, such as a medical or survey report",
    "other": "anything else, also advertising, flyers, and notes",
}
assert tuple(DOCUMENT_TYPE_HINTS) == DOCUMENT_TYPES
# Attributes a document answer gives in their own required fields; photos have none of them.
CORE_KEYS = {"document_type": "text", "document_date": "date"}


@dataclass(frozen=True)
class AttributeKey:
    key: str
    value_type: str
    description: str
    # Paperlark's own keys; the others were added for earlier documents of the tenant.
    builtin: bool = True


@dataclass(frozen=True)
class FactsInput:
    """Everything the facts of one analysis depend on: its pages and the library's vocabulary."""

    language: str
    profile: str
    pages: tuple[Page, ...]
    keys: tuple[AttributeKey, ...]
    tags: tuple[str, ...]
    extension: str
    # From the file's own metadata, never the upload: when and where a photo was taken.
    captured_at: datetime | None = None
    position: tuple[float, float] | None = None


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


def render_keys(keys: tuple[AttributeKey, ...]) -> str:
    """Standard keys first; keys added for earlier documents only as a second choice."""
    def lines(builtin: bool) -> str:
        return "\n".join(
            f"- {key.key} ({key.value_type}): {key.description}"
            for key in keys if key.builtin == builtin
        )

    standard, added = lines(True), lines(False)
    parts = [f"Standard keys, preferred:\n\n{standard}"] if standard else []
    if added:
        parts.append(f"Keys added for earlier documents, only if no standard key fits:\n\n{added}")
    return "\n\n".join(parts)


def values(facts: FactsInput) -> dict[str, str]:
    keys = render_keys(facts.keys)
    return {
        "languages": ", ".join(f"{code} ({LANGUAGE_NAMES[code]})" for code in LANGUAGES),
        "language_name": LANGUAGE_NAMES[facts.language],
        "profile": facts.profile.strip() or "(not provided)",
        "keys": keys or "(none yet)",
        "tags": ", ".join(f'"{tag}"' for tag in facts.tags) or "(none yet)",
        # The content cannot close its own block and pose as the prompt.
        "text": re.sub(r"</?\s*(document|photo)\s*>", "", render_text(facts.pages), flags=re.IGNORECASE),
    }


def render_document_prompt(facts: FactsInput) -> str:
    types = "\n".join(f"  - {name}: {hint}" for name, hint in DOCUMENT_TYPE_HINTS.items())
    return DOCUMENT_PROMPT.substitute(values(facts), document_types=types)


def render_taken(facts: FactsInput) -> str:
    """When and where the photo was taken, as its metadata states."""
    lines = []
    if facts.captured_at is not None:
        lines.append(f"Taken: {facts.captured_at:%Y-%m-%d %H:%M} (local time)")
    if facts.position is not None:
        latitude, longitude = facts.position
        lines.append(
            f"Position: {abs(latitude):.5f}° {'N' if latitude >= 0 else 'S'}, "
            f"{abs(longitude):.5f}° {'E' if longitude >= 0 else 'W'}"
        )
    return "\n".join(lines) or "(not known)"


def render_photo_prompt(facts: FactsInput) -> str:
    return PHOTO_PROMPT.substitute(values(facts), taken=render_taken(facts))
