"""The facts prompts for documents and photos, and everything they show the model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Literal, get_args

from paperlark.core.languages import LANGUAGE_NAMES, LANGUAGES
from paperlark.pipeline.types import Page

PROMPTS = Path(__file__).parent.parent / "prompts"
# Raise when a prompt or its answer rules change; recorded with each analysis.
DOCUMENT_PROMPT_VERSION = 8
PHOTO_PROMPT_VERSION = 2
DOCUMENT_PROMPT = Template((PROMPTS / "document_facts.md").read_text(encoding="utf-8"))
PHOTO_PROMPT = Template((PROMPTS / "photo_facts.md").read_text(encoding="utf-8"))
MAX_TEXT_CHARACTERS = 12_000

DocumentType = Literal[
    "invoice", "credit_note", "receipt", "order", "order_confirmation", "quote",
    "delivery_note", "contract", "statement", "payslip", "notice", "letter",
    "certificate", "application", "manual", "report", "other",
]
DOCUMENT_TYPES: tuple[str, ...] = get_args(DocumentType)
# Attributes a document answer gives in their own required fields; photos have none of them.
CORE_KEYS = {"document_type": "text", "document_date": "date"}


@dataclass(frozen=True)
class AttributeKey:
    key: str
    value_type: str
    description: str


@dataclass(frozen=True)
class FactsInput:
    """Everything the facts of one analysis depend on: its pages and the library's vocabulary."""

    language: str
    profile: str
    pages: tuple[Page, ...]
    keys: tuple[AttributeKey, ...]
    tags: tuple[str, ...]
    extension: str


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


def values(facts: FactsInput) -> dict[str, str]:
    keys = "\n".join(f"- {key.key} ({key.value_type}): {key.description}" for key in facts.keys)
    return {
        "languages": ", ".join(f"{code} ({LANGUAGE_NAMES[code]})" for code in LANGUAGES),
        "language_name": LANGUAGE_NAMES[facts.language],
        "profile": facts.profile.strip() or "(not provided)",
        "keys": keys or "(none yet)",
        "tags": ", ".join(f'"{tag}"' for tag in facts.tags) or "(none yet)",
        "text": render_text(facts.pages),
    }


def render_document_prompt(facts: FactsInput) -> str:
    return DOCUMENT_PROMPT.substitute(values(facts), document_types=", ".join(DOCUMENT_TYPES))


def render_photo_prompt(facts: FactsInput) -> str:
    return PHOTO_PROMPT.substitute(values(facts))
