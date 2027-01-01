from __future__ import annotations

import platform
from pathlib import Path

from fastapi import APIRouter

from app.core.config import get_repo_root, get_setting, get_workspaces_dir, read_settings
from app.schemas.models import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    settings = read_settings()
    repo_root = get_repo_root()
    afg_raw = Path(get_setting("AGENT_FIGURE_GALLERY_ROOT"))
    afg_path = afg_raw if afg_raw.is_absolute() else (repo_root / afg_raw)

    return HealthResponse(
        status="ok",
        version="1.0.0",
        python_version=platform.python_version(),
        repo_root=str(repo_root),
        workspaces_dir=str(get_workspaces_dir()),
        afg_mounted=afg_path.exists() and any(afg_path.iterdir()),
        configured_providers={
            "gemini": settings.secrets["GEMINI_API_KEY"].is_set,
            "openai": settings.secrets["OPENAI_API_KEY"].is_set,
            "anthropic": settings.secrets["ANTHROPIC_API_KEY"].is_set,
            "mineru": settings.secrets["MINERU_API_KEY"].is_set,
            "mistral": settings.secrets["MISTRAL_API_KEY"].is_set,
            "ieee": settings.secrets["IEEE_XPLORE_API_KEY"].is_set,
            "keirolabs": settings.secrets["KEIROLABS_API_KEY"].is_set,
        },
        default_models={
            "writer": settings.writer_model,
            "reviewer_gpt": settings.reviewer_gpt_model,
            "reviewer_claude": settings.reviewer_claude_model,
            "ocr_provider": settings.ocr_provider,
            "reader_engine": settings.reader_engine,
        },
    )
