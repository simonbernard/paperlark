from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI

from paperlark.api.dashboard import router as dashboard_router
from paperlark.api.health import router
from paperlark.api.pipeline import router as pipeline_router
from paperlark.core.config import Settings
from paperlark.core.logging import configure_logging
from paperlark.db.migrations import migrate
from paperlark.db.pool import create_pool


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    settings = Settings.from_env()
    migrate()
    pool = create_pool(settings)
    pool.open(wait=True, timeout=10)
    app.state.pool = pool
    app.state.settings = settings
    try:
        yield
    finally:
        pool.close()


app = FastAPI(title="Paperlark", version="0.0.1", lifespan=lifespan)
app.include_router(router, prefix="/api")
app.include_router(dashboard_router, prefix="/api")
app.include_router(pipeline_router, prefix="/api")
