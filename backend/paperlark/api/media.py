"""The media library: photos by day, newest first, for a gallery."""

import base64
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from paperlark.api.access import connection, library_errors, require_dev_api
from paperlark.library import documents

router = APIRouter(prefix="/media", dependencies=[Depends(require_dev_api)])


def cursor_of(row: dict[str, Any]) -> str:
    """An opaque, URL-safe position after this photo."""
    value = f"{row['taken_on'].isoformat()}|{row['created_at'].isoformat()}|{row['id']}"
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def parse_cursor(cursor: str) -> tuple[date, datetime, UUID]:
    try:
        value = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        day, created, identifier = value.split("|")
        return date.fromisoformat(day), datetime.fromisoformat(created), UUID(identifier)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid cursor") from None


@router.get("")
def photos(
    request: Request, after: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 60,
) -> dict[str, Any]:
    """A page of photos; pass `next` as `after` for the following page."""
    position = parse_cursor(after) if after else None
    with library_errors("list photos"), connection(request) as database:
        items = documents.media(database, position, limit)
    return {"items": items, "next": cursor_of(items[-1]) if len(items) == limit else None}


@router.get("/months")
def months(request: Request) -> list[dict[str, Any]]:
    with library_errors("list photo months"), connection(request) as database:
        return documents.media_months(database)
