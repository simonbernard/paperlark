"""The search plan: what the executor runs, whoever wrote it (rules, model, or client)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from paperlark.pipeline.facts.prompt import DocumentType

KEY_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"
MAX_FILTERS = 12
MAX_TEXT = 500
MAX_SUGGESTED = 6


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Range(Strict):
    @model_validator(mode="after")
    def ordered(self) -> Range:
        low, high = getattr(self, "min"), getattr(self, "max")
        if low is None and high is None:
            raise ValueError("A range needs min or max")
        if low is not None and high is not None and low > high:
            raise ValueError("min must not exceed max")
        return self


class TextAttribute(Strict):
    """A text attribute such as the partner containing the value, or spelled similarly."""

    kind: Literal["text"] = "text"
    key: str = Field(pattern=KEY_PATTERN)
    value: str = Field(min_length=1, max_length=200)


class DateAttribute(Range):
    """A date attribute such as the due date within a range; bounds are inclusive."""

    kind: Literal["date_attribute"] = "date_attribute"
    key: str = Field(pattern=KEY_PATTERN)
    min: date | None = None
    max: date | None = None


class NumberAttribute(Range):
    """A number attribute such as the gross amount within a range; bounds are inclusive."""

    kind: Literal["number"] = "number"
    key: str = Field(pattern=KEY_PATTERN)
    min: Decimal | None = Field(default=None, allow_inf_nan=False)
    max: Decimal | None = Field(default=None, allow_inf_nan=False)


class DocumentTypes(Strict):
    kind: Literal["document_type"] = "document_type"
    values: list[DocumentType] = Field(min_length=1, max_length=17)


class Tag(Strict):
    kind: Literal["tag"] = "tag"
    value: str = Field(min_length=1, max_length=60)


class InFolder(Strict):
    """Active membership in the folder or one of its subfolders; `path` is for display."""

    kind: Literal["folder"] = "folder"
    folder_id: UUID
    path: str = Field(default="", max_length=1000)


class InLibrary(Strict):
    kind: Literal["library"] = "library"
    value: Literal["documents", "photos"]


class DateRange(Range):
    """The document's date: the date it states, else the day a photo was taken, else the day it arrived."""

    kind: Literal["date"] = "date"
    min: date | None = None
    max: date | None = None


Filter = Annotated[
    TextAttribute | DateAttribute | NumberAttribute | DocumentTypes | Tag | InFolder | InLibrary
    | DateRange,
    Field(discriminator="kind"),
]

Sort = Literal["relevance", "newest", "oldest"]


class SearchPlan(Strict):
    # All filters must hold.
    filters: list[Filter] = Field(default_factory=list, max_length=MAX_FILTERS)
    # Filters offered to narrow the results, not applied; the client moves them into `filters`.
    suggested: list[Filter] = Field(default_factory=list, max_length=MAX_SUGGESTED)
    # Words that rank documents by full text, file name, and attribute values; none is required.
    text: str = Field(default="", max_length=MAX_TEXT)
    # Phrases that must occur in the text, file name, or an attribute value, such as an invoice number.
    exact: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=5)
    # What the user is looking for in their own words, for semantic search; empty for none.
    semantic: str = Field(default="", max_length=MAX_TEXT)
    sort: Sort = "relevance"

    def ranked(self) -> bool:
        """Whether words or meaning rank the results; otherwise they are listed by date.

        Exact phrases alone do not rank: they are filters, and every result contains them.
        """
        return bool(self.text.strip() or self.semantic.strip())
