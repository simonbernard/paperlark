import logging

from fastapi import APIRouter, Request
from psycopg import Error
from psycopg_pool import PoolTimeout

from paperlark.api.errors import ApiError

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request) -> dict[str, str]:
    try:
        with request.app.state.pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except (Error, PoolTimeout):
        logger.exception("Database readiness check failed")
        raise ApiError(503, "database_unavailable", "Database unavailable")
    return {"status": "ready"}
