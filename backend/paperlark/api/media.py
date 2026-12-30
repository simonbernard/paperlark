"""The media library: photos by day, newest first, for a gallery."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from paperlark.api.errors import ApiError
from paperlark.api.access import connection, library_errors, require_authenticated
from paperlark.api.paging import Limit, position, respond
from paperlark.library import documents, folders

router = APIRouter(prefix="/media", dependencies=[Depends(require_authenticated)])


@router.get("")
def photos(
    request: Request, after: str | None = None, folder_id: UUID | None = None, limit: Limit = 60,
) -> dict[str, Any]:
    """A page of photos, of one folder and its subfolders if given; pass `next` as `after` for the following page."""
    start = position(after)
    with library_errors("list photos"), connection(request) as database:
        if folder_id is not None and folders.get(database, folder_id).library != "photos":
            raise ApiError(422, "not_a_photo_folder", "Not a photo folder")
        return respond(documents.media(database, start, limit, folder_id), limit)


@router.get("/months")
def months(request: Request) -> list[dict[str, Any]]:
    with library_errors("list photo months"), connection(request) as database:
        return documents.media_months(database)
