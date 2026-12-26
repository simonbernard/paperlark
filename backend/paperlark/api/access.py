"""Access rules shared by routers until authentication exists."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import Header, HTTPException, Request
from psycopg import Connection, Error
from psycopg_pool import PoolTimeout

from paperlark.library import changes
from paperlark.library.documents import DocumentNotFound
from paperlark.library.folders import FolderConflict, FolderNotFound
from paperlark.library.suggestions import SuggestionNotFound
from paperlark.pipeline.types import StepFailed

logger = logging.getLogger(__name__)

# Browsers cannot send this header cross-site without a CORS preflight, which
# the API never allows; it keeps other websites from posting to localhost.
RequestHeader = Annotated[Literal["1"], Header(alias="X-Paperlark-Request")]


def require_dev_api(request: Request) -> None:
    if not request.app.state.settings.dev_api_enabled:
        raise HTTPException(status_code=404, detail="Not found")


DATABASE_ERRORS = (Error, PoolTimeout)


@contextmanager
def library_errors(action: str) -> Iterator[None]:
    """Translate library and database errors into HTTP responses."""
    try:
        yield
    except (DocumentNotFound, FolderNotFound, SuggestionNotFound) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except FolderConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except StepFailed as exc:
        raise HTTPException(status_code=409, detail=exc.message) from None
    except DATABASE_ERRORS:
        logger.exception("Could not %s", action)
        raise HTTPException(status_code=503, detail="Library database is unavailable") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@contextmanager
def transaction(request: Request) -> Iterator[Connection[Any]]:
    """A transaction that changes the library; it takes the library write lock first."""
    with request.app.state.pool.connection(timeout=5) as connection, connection.transaction():
        changes.lock(connection)
        yield connection


@contextmanager
def connection(request: Request) -> Iterator[Connection[Any]]:
    with request.app.state.pool.connection(timeout=5) as connection:
        yield connection
