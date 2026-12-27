"""Access rules shared by routers until authentication exists.

Until then the API serves one tenant, `DEV_TENANT`; routers reach the
database and files only through `tenant_pool`, `connection`, `transaction`,
and `data_dir`, which are bound to it.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Header, HTTPException, Request
from psycopg import Connection, Error
from psycopg_pool import PoolTimeout

from paperlark.db import tenancy
from paperlark.db.tenancy import TenantPool
from paperlark.jobs import library_match
from paperlark.library import changes
from paperlark.library.documents import DocumentNotFound, RevisionConflict
from paperlark.library.folders import FolderConflict, FolderNotFound
from paperlark.library.suggestions import SuggestionNotFound

logger = logging.getLogger(__name__)

# Browsers cannot send this header cross-site without a CORS preflight, which
# the API never allows; it keeps other websites from posting to localhost.
RequestHeader = Annotated[Literal["1"], Header(alias="X-Paperlark-Request")]


def require_dev_api(request: Request) -> None:
    if not request.app.state.settings.dev_api_enabled:
        raise HTTPException(status_code=404, detail="Not found")


def tenant_pool(request: Request) -> TenantPool:
    tenant_id = request.app.state.tenant_id
    if tenant_id is None:
        raise HTTPException(status_code=404, detail="Not found")
    return TenantPool(request.app.state.pool, tenant_id)


def data_dir(request: Request) -> Path:
    return tenancy.data_dir(request.app.state.settings.data_dir, tenant_pool(request).tenant_id)


DATABASE_ERRORS = (Error, PoolTimeout)


@contextmanager
def library_errors(action: str) -> Iterator[None]:
    """Translate library and database errors into HTTP responses."""
    try:
        yield
    except (DocumentNotFound, FolderNotFound, SuggestionNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except (FolderConflict, RevisionConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except DATABASE_ERRORS:
        logger.exception("Could not %s", action)
        raise HTTPException(status_code=503, detail="Library database is unavailable") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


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
