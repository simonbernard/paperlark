"""Cursor paging for listings: each page ends with an opaque cursor for the next one."""

import base64
import json
from typing import Annotated, Any

from fastapi import Query

from paperlark.api.errors import ApiError

# How many items a page holds; listings show this many at a time unless asked for fewer.
Limit = Annotated[int, Query(ge=1, le=200)]
DEFAULT_LIMIT = 100


def position(cursor: str | None) -> list[str] | None:
    """The sort values a cursor stands for; the listing checks them against its order."""
    if cursor is None:
        return None
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, UnicodeDecodeError):
        raise ApiError(422, "invalid_cursor", "Invalid cursor") from None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ApiError(422, "invalid_cursor", "Invalid cursor")
    return value


def cursor(values: list[str]) -> str:
    return base64.urlsafe_b64encode(json.dumps(values).encode()).decode().rstrip("=")


def respond(rows: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    """A page of at most `limit` items, from rows fetched with one extra to tell if more follow."""
    items = [{key: value for key, value in row.items() if key != "position"} for row in rows[:limit]]
    return {"items": items, "next": cursor(rows[limit - 1]["position"]) if len(rows) > limit else None}
