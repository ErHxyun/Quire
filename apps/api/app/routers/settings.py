from __future__ import annotations

import asyncio
import time

import httpx
from fastapi import APIRouter

from app.core.config import SECRET_KEYS, get_setting, read_settings, update_settings
from app.core.llm_client import generate_text
from app.schemas.models import (
    KeyTestItem,
    SettingsReadResponse,
    SettingsTestResponse,
    SettingsUpdateRequest,
)
from app.services.literature.connectors import semantic_scholar_get

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsReadResponse)
async def api_get_settings() -> SettingsReadResponse:
    return read_settings()


@router.put("", response_model=SettingsReadResponse)
async def api_update_settings(payload: SettingsUpdateRequest) -> SettingsReadResponse:
    return update_settings(payload)


async def _probe_single_key(key: str) -> KeyTestItem:
    val = get_setting(key).strip()
    if not val:
        return KeyTestItem(key=key, status="unset", detail="Not set")

    t0 = time.perf_counter()
    try:
        if key == "GEMINI_API_KEY":
            model = get_setting("WRITER_MODEL") or "gemini-4-neon"
            _, resolved = await generate_text(
                "Reply with OK",
                model_spec=f"gemini:{model}",
                max_tokens=128,
                timeout=25.0,
            )
            detail = f"OK ({resolved})"
        elif key == "OPENAI_API_KEY":
            model = get_setting("REVIEWER_GPT_MODEL") or "gpt-6.3-astra"
            _, resolved = await generate_text(
                "Reply with OK",
                model_spec=f"openai:{model}",
                max_tokens=128,
                timeout=25.0,
            )
            detail = f"OK ({resolved})"
        elif key == "ANTHROPIC_API_KEY":
            model = get_setting("REVIEWER_CLAUDE_MODEL") or "claude-opus-5-6"
            _, resolved = await generate_text(
                "Reply with OK",
                model_spec=f"anthropic:{model}",
                max_tokens=128,
                timeout=25.0,
            )
            detail = f"OK ({resolved})"
        elif key == "MINERU_API_KEY":
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    "https://mineru.net/api/v4/file-urls/batch",
                    headers={
                        "Authorization": f"Bearer {val}",
                        "Content-Type": "application/json",
                    },
                    json={"model_version": "vlm", "files": [{"name": "ping.pdf", "data_id": "ping"}]},
                )
                r.raise_for_status()
                body = r.json()
                if body.get("code") != 0:
                    raise RuntimeError(str(body.get("msg") or body))
            detail = "OK (MinerU v4)"
        elif key == "MISTRAL_API_KEY":
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get(
                    "https://api.mistral.ai/v1/models",
                    headers={"Authorization": f"Bearer {val}"},
                )
                if r.is_error:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
            detail = "OK (Mistral)"
        elif key == "NCBI_API_KEY":
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(
                    "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                    params={"db": "pubmed", "term": "attention", "retmax": 1, "retmode": "json", "api_key": val},
                )
                r.raise_for_status()
            detail = "OK (PubMed)"
        elif key == "IEEE_XPLORE_API_KEY":
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(
                    "https://ieeexploreapi.ieee.org/api/v1/search/articles",
                    params={"apikey": val, "querytext": "transformer", "max_records": 1},
                )
                if r.is_error:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
            detail = "OK (IEEE Xplore)"
        elif key == "KEIROLABS_API_KEY":
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    "https://api.keirolabs.cloud/api/v2/search/lite",
                    headers={
                        "Authorization": f"Bearer {val}",
                        "Content-Type": "application/json",
                    },
                    json={"query": "transformer attention", "maxResults": 1},
                )
                if r.is_error:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
            detail = "OK (KeiroLabs)"
        elif key == "SEMANTIC_SCHOLAR_API_KEY":
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await semantic_scholar_get(
                    client,
                    "https://api.semanticscholar.org/graph/v1/paper/search",
                    params={"query": "transformer", "limit": 1},
                    api_key=val,
                )
                if r.is_error:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
            detail = "OK (Semantic Scholar · 1 RPS guarded)"
        else:
            detail = "OK"

        ms = int((time.perf_counter() - t0) * 1000)
        return KeyTestItem(key=key, status="ok", detail=detail, latency_ms=ms)
    except Exception as exc:  # noqa: BLE001
        ms = int((time.perf_counter() - t0) * 1000)
        return KeyTestItem(key=key, status="error", detail=str(exc)[:240], latency_ms=ms)


@router.post("/test", response_model=SettingsTestResponse)
async def api_test_settings() -> SettingsTestResponse:
    results = await asyncio.gather(*(_probe_single_key(k) for k in SECRET_KEYS))
    return SettingsTestResponse(results=list(results))
