from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI

from paperlark.api import errors
from paperlark.api.auth import router as auth_router
from paperlark.api.documents import router as documents_router
from paperlark.api.folders import router as folders_router
from paperlark.api.health import router
from paperlark.api.media import router as media_router
from paperlark.api.search import router as search_router
from paperlark.api.settings import router as settings_router
from paperlark.api.suggestions import router as suggestions_router
from paperlark.api.sync import router as sync_router
from paperlark.api.uploads import router as uploads_router
from paperlark.api.users import router as users_router
from paperlark.core.config import Settings
from paperlark.core.logging import configure_logging
from paperlark.core.models import OllamaClient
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
    # Search interprets queries and embeds them with the configured models.
    app.state.models = OllamaClient(settings.model_url)
    try:
        yield
    finally:
        pool.close()


app = FastAPI(title="Paperlark", version="0.0.1", lifespan=lifespan)
errors.install(app)
app.include_router(router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(users_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(uploads_router, prefix="/api")
app.include_router(folders_router, prefix="/api")
app.include_router(documents_router, prefix="/api")
app.include_router(media_router, prefix="/api")
app.include_router(sync_router, prefix="/api")
app.include_router(suggestions_router, prefix="/api")
app.include_router(search_router, prefix="/api")
