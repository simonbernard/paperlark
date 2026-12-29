"""Suggested new folders for open documents: list, accept, dismiss."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import (
    RequestHeader, connection, library_errors, require_authenticated, transaction,
)
from paperlark.library import suggestions

router = APIRouter(prefix="/suggestions", dependencies=[Depends(require_authenticated)])


class NewFolderChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1000)


@router.get("/new-folders")
def new_folders(request: Request) -> list[dict[str, Any]]:
    with library_errors("list suggested folders"), connection(request) as database:
        return suggestions.new_folders(database)


@router.post("/new-folders/accept")
def accept_new_folder(
    request: Request, body: NewFolderChoice, _header: RequestHeader,
) -> dict[str, Any]:
    """Create the folder and put every document it was suggested for into it."""
    with library_errors("accept a suggested folder"), transaction(request) as database:
        folder = suggestions.accept_new_folder(database, body.path)
        return {"id": folder.id, "path": folder.path}


@router.post("/new-folders/dismiss")
def dismiss_new_folder(
    request: Request, body: NewFolderChoice, _header: RequestHeader,
) -> dict[str, Any]:
    """Never suggest this new folder again."""
    with library_errors("dismiss a suggested folder"), transaction(request) as database:
        suggestions.dismiss_new_folder(database, body.path)
        return {"dismissed": body.path}
