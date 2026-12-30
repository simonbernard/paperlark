"""Onboarding, login, invitations, and the current user's password and sessions."""

import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.errors import ApiError
from paperlark import accounts, auth
from paperlark.api.access import (
    DATABASE_ERRORS, RequestHeader, account_errors, require_authenticated, tenant_pool,
)

router = APIRouter(prefix="/auth")
logger = logging.getLogger(__name__)
COOKIE = "paperlark_session"


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    kind: Literal["browser", "device"] = "browser"
    label: str = Field(default="Browser", min_length=1, max_length=100, pattern=r".*\S.*")


@router.post("/login")
def login(body: Login, request: Request, response: Response, _header: RequestHeader) -> dict:
    try:
        result = auth.login(
            request.app.state.pool, body.email, body.password, body.kind, body.label,
        )
    except DATABASE_ERRORS:
        logger.exception("Could not log in")
        raise ApiError(503, "database_unavailable", "Authentication database is unavailable") from None
    if result is None:
        raise ApiError(401, "invalid_credentials", "Invalid credentials or account temporarily locked")
    token, principal = result
    response.headers["Cache-Control"] = "no-store"
    if body.kind == "browser":
        _set_cookie(response, token)
    return {
        "email": principal.email,
        "tenant_id": str(principal.tenant_id),
        **({"token": token} if body.kind == "device" else {}),
    }


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE, token, max_age=30 * 24 * 60 * 60, httponly=True, secure=True,
        samesite="strict", path="/",
    )


def _signed_in(response: Response, result: tuple[str, auth.Principal]) -> dict:
    token, principal = result
    response.headers["Cache-Control"] = "no-store"
    _set_cookie(response, token)
    return {"email": principal.email, "tenant_id": str(principal.tenant_id)}


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=12, max_length=1024)
    label: str = Field(default="Browser", min_length=1, max_length=100, pattern=r".*\S.*")
    # The library's language, and with it the interface's; the default language if left out.
    language: Literal["de", "en"] | None = None


class InvitationToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=200)


class Acceptance(InvitationToken):
    password: str = Field(min_length=12, max_length=1024)
    label: str = Field(default="Browser", min_length=1, max_length=100, pattern=r".*\S.*")


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


@router.get("/setup")
def setup_state(request: Request) -> dict:
    with account_errors("check the setup"):
        return {"required": accounts.setup_required(request.app.state.pool)}


@router.post("/setup")
def set_up(body: Setup, request: Request, response: Response, _header: RequestHeader) -> dict:
    with account_errors("set up Paperlark"):
        return _signed_in(response, accounts.set_up(
            request.app.state.pool, request.app.state.settings.data_dir,
            body.name, body.email, body.password, body.label, body.language,
        ))


# The token travels in the body, so that it does not appear in access logs.
@router.post("/invitations/lookup")
def read_invitation(body: InvitationToken, request: Request, _header: RequestHeader) -> dict:
    with account_errors("read the invitation"):
        return accounts.read_invitation(request.app.state.pool, body.token)


@router.post("/invitations/accept")
def accept_invitation(
    body: Acceptance, request: Request, response: Response, _header: RequestHeader,
) -> dict:
    with account_errors("accept the invitation"):
        return _signed_in(response, accounts.accept_invitation(
            request.app.state.pool, body.token, body.password, body.label,
        ))


@router.put("/password", dependencies=[Depends(require_authenticated)])
def change_password(body: PasswordChange, request: Request, _header: RequestHeader) -> dict:
    with account_errors("change the password"):
        accounts.change_password(
            tenant_pool(request), request.state.principal,
            body.current_password, body.new_password,
        )
    return {"ok": True}


@router.get("/me", dependencies=[Depends(require_authenticated)])
def me(request: Request) -> dict:
    principal = request.state.principal
    return {"email": principal.email, "tenant_id": str(principal.tenant_id)}


@router.get("/sessions", dependencies=[Depends(require_authenticated)])
def sessions(request: Request) -> list[dict]:
    principal = request.state.principal
    try:
        with tenant_pool(request).connection(timeout=5) as conn:
            return conn.execute(
                """
                SELECT id, label, kind, created_at, last_used_at, expires_at,
                       id = %s AS current
                FROM sessions WHERE user_id = %s AND (expires_at IS NULL OR expires_at > now())
                ORDER BY created_at DESC
                """,
                (principal.session_id, principal.user_id),
            ).fetchall()
    except DATABASE_ERRORS:
        logger.exception("Could not list sessions")
        raise ApiError(503, "database_unavailable", "Authentication database is unavailable") from None


@router.delete("/sessions/{session_id}", dependencies=[Depends(require_authenticated)])
def revoke(session_id: UUID, request: Request, response: Response, _header: RequestHeader) -> dict:
    principal = request.state.principal
    try:
        with tenant_pool(request).connection(timeout=5) as conn:
            deleted = conn.execute(
                "DELETE FROM sessions WHERE id = %s AND user_id = %s RETURNING id",
                (session_id, principal.user_id),
            ).fetchone()
    except DATABASE_ERRORS:
        logger.exception("Could not revoke session")
        raise ApiError(503, "database_unavailable", "Authentication database is unavailable") from None
    if deleted is None:
        raise ApiError(404, "session_not_found", "Session not found")
    if session_id == principal.session_id:
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}
