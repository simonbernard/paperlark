"""Access rules shared by routers."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Header, Request
from psycopg import Connection, Error
from psycopg_pool import PoolTimeout

from paperlark import accounts
from paperlark.api.errors import ApiError, from_exception
from paperlark.db import tenancy
from paperlark.db.tenancy import TenantPool
from paperlark.auth import authenticate_session
from paperlark.jobs import library_match
from paperlark.library import changes
from paperlark.library.documents import DocumentNotFound, RevisionConflict
from paperlark.library.folders import FolderConflict, FolderNotFound
from paperlark.library.suggestions import SuggestionNotFound

logger = logging.getLogger(__name__)

# Browsers cannot send this header cross-site without a CORS preflight, which
# the API never allows; it keeps other websites from posting to localhost.
RequestHeader = Annotated[Literal["1"], Header(alias="X-Paperlark-Request")]


def require_authenticated(request: Request) -> None:
    authorization = request.headers.get("authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise ApiError(401, "authentication_required", "Authentication required")
    else:
        token = request.cookies.get("paperlark_session", "")
    try:
        principal = authenticate_session(request.app.state.pool, token)
    except DATABASE_ERRORS:
        logger.exception("Could not authenticate session")
        raise ApiError(503, "database_unavailable", "Authentication database is unavailable") from None
    if principal is None:
        raise ApiError(401, "authentication_required", "Authentication required")
    request.state.principal = principal


def tenant_pool(request: Request) -> TenantPool:
    return TenantPool(request.app.state.pool, request.state.principal.tenant_id)


def data_dir(request: Request) -> Path:
    return tenancy.data_dir(request.app.state.settings.data_dir, tenant_pool(request).tenant_id)


DATABASE_ERRORS = (Error, PoolTimeout)


@contextmanager
def account_errors(action: str) -> Iterator[None]:
    """Translate account and database errors into HTTP responses."""
    try:
        yield
    except accounts.ActorRemoved as exc:
        raise from_exception(401, exc, "authentication_required") from None
    except (accounts.NotFound, accounts.InvitationInvalid) as exc:
        raise from_exception(404, exc, "not_found") from None
    except (accounts.SetupClosed, accounts.EmailTaken) as exc:
        raise from_exception(409, exc, "conflict") from None
    except (accounts.NotAllowed, ValueError) as exc:
        raise from_exception(422, exc, "invalid_request") from None
    except DATABASE_ERRORS:
        logger.exception("Could not %s", action)
        raise ApiError(503, "database_unavailable", "Authentication database is unavailable") from None


@contextmanager
def library_errors(action: str) -> Iterator[None]:
    """Translate library and database errors into HTTP responses."""
    try:
        yield
    except (DocumentNotFound, FolderNotFound, SuggestionNotFound) as exc:
        raise from_exception(404, exc, "not_found") from None
    except (FolderConflict, RevisionConflict) as exc:
        raise from_exception(409, exc, "conflict") from None
    except DATABASE_ERRORS:
        logger.exception("Could not %s", action)
        raise ApiError(503, "database_unavailable", "Library database is unavailable") from None
    except ValueError as exc:
        raise from_exception(422, exc, "invalid_request") from None


@contextmanager
def transaction(request: Request) -> Iterator[Connection[Any]]:
    """A transaction that changes the library; it takes the library write lock first.

    The user's changes may change which folders fit any document, so the
    transaction also asks the library job to match stale documents again.
    """
    with tenant_pool(request).connection(timeout=5) as connection, connection.transaction():
        changes.lock(connection)
        yield connection
        library_match.request(connection)


@contextmanager
def connection(request: Request) -> Iterator[Connection[Any]]:
    with tenant_pool(request).connection(timeout=5) as connection:
        yield connection
