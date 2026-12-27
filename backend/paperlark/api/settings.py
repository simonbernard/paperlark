"""The owner's filing settings."""

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg import Error
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, ConfigDict, Field

from paperlark.api.access import RequestHeader, require_dev_api, tenant_pool
from paperlark.core.languages import LANGUAGES
from paperlark.pipeline.profile import load_profile, save_profile

router = APIRouter(prefix="/settings", dependencies=[Depends(require_dev_api)])
logger = logging.getLogger(__name__)


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["de", "en"]
    profile: str = Field(default="", max_length=4000)


@router.get("")
def get_settings(request: Request) -> dict[str, Any]:
    try:
        saved = load_profile(tenant_pool(request))
    except (Error, PoolTimeout):
        logger.exception("Could not load settings")
        raise HTTPException(status_code=503, detail="Settings database is unavailable") from None
    return {
        "settings": saved or {"language": "de", "profile": "", "updated_at": None},
        "saved": saved is not None,
        "languages": list(LANGUAGES),
    }


@router.put("")
def update_settings(
    request: Request, body: SettingsUpdate, _request_header: RequestHeader,
) -> dict[str, Any]:
    try:
        save_profile(tenant_pool(request), body.language, body.profile)
    except (Error, PoolTimeout):
        logger.exception("Could not save settings")
        raise HTTPException(status_code=503, detail="Settings database is unavailable") from None
    return get_settings(request)
