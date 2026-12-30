"""The tenant's name and filing settings."""

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from psycopg import Error
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, ConfigDict, Field

from paperlark.accounts import rename_tenant, tenant_name
from paperlark.api.access import RequestHeader, require_authenticated, tenant_pool
from paperlark.api.errors import ApiError, from_exception
from paperlark.core.languages import LANGUAGES
from paperlark.pipeline.profile import (
    DEFAULT_LANGUAGE, LanguageLocked, language_locked, load_profile, save_profile,
)

router = APIRouter(prefix="/settings", dependencies=[Depends(require_authenticated)])
logger = logging.getLogger(__name__)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["de", "en"]
    profile: str = Field(default="", max_length=4000)
    # The tenant's name; unchanged if left out.
    name: str | None = Field(default=None, max_length=255, pattern=r".*\S.*")


@router.get("")
def get_settings(request: Request) -> dict[str, Any]:
    try:
        saved = load_profile(tenant_pool(request))
        locked = language_locked(tenant_pool(request))
        name = tenant_name(tenant_pool(request))
    except (Error, PoolTimeout):
        logger.exception("Could not load settings")
        raise ApiError(503, "database_unavailable", "Settings database is unavailable") from None
    return {
        "name": name,
        "settings": saved or {"language": DEFAULT_LANGUAGE, "profile": "", "updated_at": None},
        "saved": saved is not None,
        # The language is fixed once the library holds a document.
        "language_locked": locked,
        "languages": list(LANGUAGES),
    }


@router.put("")
def update_settings(
    request: Request, body: SettingsUpdate, _request_header: RequestHeader,
) -> dict[str, Any]:
    try:
        save_profile(tenant_pool(request), body.language, body.profile)
        if body.name is not None:
            rename_tenant(tenant_pool(request), body.name)
    except LanguageLocked as exc:
        raise from_exception(409, exc, "language_locked") from None
    except (Error, PoolTimeout):
        logger.exception("Could not save settings")
        raise ApiError(503, "database_unavailable", "Settings database is unavailable") from None
    return get_settings(request)
