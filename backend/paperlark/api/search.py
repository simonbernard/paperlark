"""Search the library: one query, interpreted into a visible, editable plan."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from paperlark.api.access import RequestHeader, library_errors, require_authenticated, tenant_pool
from paperlark.search import service
from paperlark.search.conditions import Scope
from paperlark.search.plan import SearchPlan

router = APIRouter(prefix="/search", dependencies=[Depends(require_authenticated)])


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=500)
    library: Literal["documents", "photos", "all"] = "all"
    # Only this folder and its subfolders.
    folder_id: UUID | None = None
    # Only documents still in the inbox; the inbox is a flag, not a folder.
    inbox: bool = False
    # Search the trash instead of the library.
    deleted: bool = False
    # auto: rules, and the model for natural language; rules: rules only, at once, with `refine`
    # telling whether auto would read the query with the model; plan: run `plan` as given.
    mode: Literal["auto", "rules", "plan"] = "auto"
    plan: SearchPlan | None = None
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000)

    @model_validator(mode="after")
    def plan_with_mode(self) -> "SearchRequest":
        if (self.mode == "plan") != (self.plan is not None):
            raise ValueError("Send a plan exactly with mode plan")
        if sum((self.folder_id is not None, self.inbox, self.deleted)) > 1:
            raise ValueError("Choose at most one of folder_id, inbox, or deleted")
        return self


@router.post("")
def search(request: Request, body: SearchRequest, _header: RequestHeader) -> dict[str, Any]:
    """Results with the plan they come from, so the client can show and edit it."""
    query = service.Query(
        text=body.q,
        scope=Scope(None if body.library == "all" else body.library, body.folder_id, body.inbox, body.deleted),
        mode=body.mode, plan=body.plan, limit=body.limit, offset=body.offset,
    )
    with library_errors("search"):
        return service.search(
            tenant_pool(request), request.app.state.models, request.app.state.settings, query,
        )
