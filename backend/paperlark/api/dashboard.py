import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from psycopg import Error
from psycopg_pool import PoolTimeout

from paperlark.jobs.queries import list_jobs

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/jobs")
def jobs(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    try:
        rows = list_jobs(request.app.state.pool, limit + 1, offset)
    except (Error, PoolTimeout):
        logger.exception("Could not load jobs")
        raise HTTPException(status_code=503, detail="Could not load jobs") from None
    return {"items": rows[:limit], "has_more": len(rows) > limit}
