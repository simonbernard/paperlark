"""The tenant's users and pending invitations; every user may manage them."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from paperlark import accounts
from paperlark.api.access import RequestHeader, account_errors, require_authenticated, tenant_pool

router = APIRouter(prefix="/users", dependencies=[Depends(require_authenticated)])


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)


@router.get("")
def users(request: Request) -> list[dict]:
    with account_errors("list users"):
        return [
            {**user, "current": user["id"] == request.state.principal.user_id}
            for user in accounts.list_users(tenant_pool(request))
        ]


@router.delete("/{user_id}")
def remove(user_id: UUID, request: Request, _header: RequestHeader) -> dict:
    with account_errors("remove the user"):
        accounts.remove_user(tenant_pool(request), request.state.principal.user_id, user_id)
    return {"ok": True}


@router.get("/invitations")
def invitations(request: Request) -> list[dict]:
    with account_errors("list invitations"):
        return accounts.list_invitations(tenant_pool(request))


@router.post("/invitations")
def invite(body: Invite, request: Request, response: Response, _header: RequestHeader) -> dict:
    with account_errors("create the invitation"):
        token, invitation = accounts.invite(
            tenant_pool(request), request.state.principal.user_id, body.email,
        )
    response.headers["Cache-Control"] = "no-store"
    return {**invitation, "token": token}


@router.delete("/invitations/{invitation_id}")
def revoke(invitation_id: UUID, request: Request, _header: RequestHeader) -> dict:
    with account_errors("revoke the invitation"):
        accounts.revoke_invitation(tenant_pool(request), invitation_id)
    return {"ok": True}
