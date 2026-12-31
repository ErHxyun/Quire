from __future__ import annotations

from fastapi import APIRouter

from app.core.config import read_settings, update_settings
from app.schemas.models import SettingsReadResponse, SettingsUpdateRequest

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsReadResponse)
async def api_get_settings() -> SettingsReadResponse:
    return read_settings()


@router.put("", response_model=SettingsReadResponse)
async def api_update_settings(payload: SettingsUpdateRequest) -> SettingsReadResponse:
    return update_settings(payload)
