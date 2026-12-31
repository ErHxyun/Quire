from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from app.core.config import get_setting


class LlmConfigurationError(RuntimeError):
    """Raised when the requested LLM provider has no configured API key."""


def _is_modern_openai_model(model: str) -> bool:
    low = model.lower()
    return low.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))


def _normalize_anthropic_model(model: str) -> str:
    # Convert accidental dot versions like 'claude-opus-5.5' -> 'claude-opus-5-5'
    return re.sub(r"(claude-(?:opus|sonnet|haiku)-\d+)\.(\d+)", r"\1-\2", model.strip())


def _is_modern_anthropic_model(model: str) -> bool:
    low = model.lower()
    return low.startswith(("claude-opus-4-7", "claude-opus-5", "claude-sonnet-5", "claude-haiku-5"))


def _normalize_gemini_model(model: str) -> str:
    cleaned = model.strip()
    if cleaned.lower() == "gemini-neon":
        return "gemini-4-neon"
    return cleaned


def _raise_provider_error(resp: httpx.Response, provider: str) -> None:
    if not resp.is_error:
        return
    detail = ""
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("status") or err)
            elif err:
                detail = str(err)
            elif payload.get("message"):
                detail = str(payload["message"])
    except Exception:  # noqa: BLE001
        detail = resp.text.strip()[:240]
    detail = (detail or resp.reason_phrase or "Request failed")[:300]
    raise RuntimeError(f"{provider} HTTP {resp.status_code}: {detail}")


def parse_model_spec(spec: str, default_provider: str = "gemini") -> tuple[str, str]:
    """Parse 'provider:model_id' or bare 'model_id' into (provider, model_id)."""
    cleaned = spec.strip()
    if ":" in cleaned:
        prov, model = cleaned.split(":", 1)
        prov_l = prov.strip().lower()
        if prov_l in ("gemini", "openai", "anthropic"):
            return prov_l, model.strip()
    low = cleaned.lower()
    if low.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai", cleaned
    if low.startswith("claude"):
        return "anthropic", cleaned
    if low.startswith("gemini"):
        return "gemini", cleaned
    return default_provider, cleaned


def resolve_first_available_model(
    preferred_specs: list[str] | None = None,
) -> tuple[str, str] | None:
    """Return the first (provider, model) whose API key is configured in local settings."""
    candidates = preferred_specs or [
        f"gemini:{get_setting('WRITER_MODEL') or 'gemini-4-neon'}",
        f"openai:{get_setting('REVIEWER_GPT_MODEL') or 'gpt-6.3-astra'}",
        f"anthropic:{get_setting('REVIEWER_CLAUDE_MODEL') or 'claude-opus-5-6'}",
    ]
    key_map = {
        "gemini": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }
    for spec in candidates:
        provider, model = parse_model_spec(spec)
        if get_setting(key_map[provider]):
            return provider, model
    return None


async def generate_text(
    prompt: str,
    system_prompt: str = "",
    model_spec: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 4096,
    timeout: float = 90.0,
) -> tuple[str, str]:
    """
    Unified direct-API text generation across Gemini, OpenAI, and Anthropic.
    Returns (response_text, resolved_model_label).
    """
    if model_spec:
        provider, model = parse_model_spec(model_spec)
    else:
        resolved = resolve_first_available_model()
        if resolved is None:
            raise LlmConfigurationError(
                "No LLM API key configured (GEMINI_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY)."
            )
        provider, model = resolved

    if provider == "gemini":
        model = _normalize_gemini_model(model)
        text = await _call_gemini(prompt, system_prompt, model, temperature, max_tokens, timeout)
    elif provider == "openai":
        text = await _call_openai(prompt, system_prompt, model, temperature, max_tokens, timeout)
    elif provider == "anthropic":
        model = _normalize_anthropic_model(model)
        text = await _call_anthropic(prompt, system_prompt, model, temperature, max_tokens, timeout)
    else:
        raise LlmConfigurationError(f"Unsupported LLM provider: {provider}")

    return text, f"{provider}:{model}"


async def _call_gemini(
    prompt: str,
    system_prompt: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> str:
    api_key = get_setting("GEMINI_API_KEY")
    if not api_key:
        raise LlmConfigurationError("GEMINI_API_KEY is not configured in Settings.")
    base = (
        get_setting("GEMINI_BASE_URL").rstrip("/")
        or "https://generativelanguage.googleapis.com/v1beta"
    )
    endpoint = f"{base}/models/{model}:generateContent"

    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }
    if system_prompt.strip():
        body["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            endpoint,
            headers={
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            },
            json=body,
        )
        _raise_provider_error(resp, "Gemini")
        data = resp.json()

    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned empty candidates: {data}")
    parts = candidates[0].get("content", {}).get("parts", [])
    text_parts = [str(p.get("text", "")) for p in parts if p.get("text") and not p.get("thought")]
    if not text_parts:
        text_parts = [str(p.get("text", "")) for p in parts if p.get("text")]
    return "".join(text_parts).strip()


async def _call_openai(
    prompt: str,
    system_prompt: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> str:
    api_key = get_setting("OPENAI_API_KEY")
    if not api_key:
        raise LlmConfigurationError("OPENAI_API_KEY is not configured in Settings.")
    base = get_setting("OPENAI_BASE_URL").rstrip("/") or "https://api.openai.com/v1"
    endpoint = f"{base}/chat/completions"

    messages: list[dict[str, str]] = []
    if system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})
    messages.append({"role": "user", "content": prompt})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
    }
    if _is_modern_openai_model(model):
        payload["max_completion_tokens"] = max_tokens
    else:
        payload["max_tokens"] = max_tokens
        payload["temperature"] = temperature

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        _raise_provider_error(resp, "OpenAI")
        data = resp.json()

    return str(data["choices"][0]["message"].get("content") or "").strip()


async def _call_anthropic(
    prompt: str,
    system_prompt: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> str:
    api_key = get_setting("ANTHROPIC_API_KEY")
    if not api_key:
        raise LlmConfigurationError("ANTHROPIC_API_KEY is not configured in Settings.")
    base = get_setting("ANTHROPIC_BASE_URL").rstrip("/") or "https://api.anthropic.com"
    endpoint = f"{base}/v1/messages"

    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if not _is_modern_anthropic_model(model):
        body["temperature"] = temperature
    if system_prompt.strip():
        body["system"] = system_prompt.strip()

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            endpoint,
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json=body,
        )
        _raise_provider_error(resp, "Anthropic")
        data = resp.json()

    blocks = data.get("content") or []
    return "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()


def extract_json_object(raw: str) -> dict[str, Any]:
    """Robustly extract a JSON object from an LLM response (fenced or bare)."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    if fence:
        return json.loads(fence.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("No valid JSON object found in model output")


async def generate_with_image(
    prompt: str,
    image_bytes: bytes,
    mime_type: str = "image/png",
    system_prompt: str = "",
    model_spec: str | None = None,
    timeout: float = 90.0,
) -> tuple[str, str]:
    """Multimodal VLM call across Gemini, OpenAI, or Anthropic for Stage 6 visual figure QA."""
    if model_spec:
        provider, model = parse_model_spec(model_spec)
    else:
        resolved = resolve_first_available_model()
        if resolved is None:
            raise LlmConfigurationError("No VLM API key configured for visual inspection.")
        provider, model = resolved

    b64 = base64.b64encode(image_bytes).decode("ascii")

    if provider == "gemini":
        model = _normalize_gemini_model(model)
        api_key = get_setting("GEMINI_API_KEY")
        if not api_key:
            raise LlmConfigurationError("GEMINI_API_KEY is not configured.")
        base = (
            get_setting("GEMINI_BASE_URL").rstrip("/")
            or "https://generativelanguage.googleapis.com/v1beta"
        )
        endpoint = f"{base}/models/{model}:generateContent"
        body: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": mime_type, "data": b64}},
                    ],
                }
            ],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1800},
        }
        if system_prompt.strip():
            body["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                endpoint,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=body,
            )
            _raise_provider_error(resp, "Gemini")
            data = resp.json()
        parts = data["candidates"][0].get("content", {}).get("parts", [])
        text_parts = [
            str(p.get("text", "")) for p in parts if p.get("text") and not p.get("thought")
        ]
        if not text_parts:
            text_parts = [str(p.get("text", "")) for p in parts if p.get("text")]
        return "".join(text_parts).strip(), f"gemini:{model}"

    if provider == "openai":
        api_key = get_setting("OPENAI_API_KEY")
        if not api_key:
            raise LlmConfigurationError("OPENAI_API_KEY is not configured.")
        base = get_setting("OPENAI_BASE_URL").rstrip("/") or "https://api.openai.com/v1"
        messages: list[dict[str, Any]] = []
        if system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt.strip()})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                ],
            }
        )
        payload: dict[str, Any] = {"model": model, "messages": messages}
        if _is_modern_openai_model(model):
            payload["max_completion_tokens"] = 1800
        else:
            payload["max_tokens"] = 1800
            payload["temperature"] = 0.1
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            _raise_provider_error(resp, "OpenAI")
            data = resp.json()
        return str(data["choices"][0]["message"].get("content") or "").strip(), f"openai:{model}"

    if provider == "anthropic":
        model = _normalize_anthropic_model(model)
        api_key = get_setting("ANTHROPIC_API_KEY")
        if not api_key:
            raise LlmConfigurationError("ANTHROPIC_API_KEY is not configured.")
        base = get_setting("ANTHROPIC_BASE_URL").rstrip("/") or "https://api.anthropic.com"
        body = {
            "model": model,
            "max_tokens": 1800,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": mime_type, "data": b64},
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        }
        if not _is_modern_anthropic_model(model):
            body["temperature"] = 0.1
        if system_prompt.strip():
            body["system"] = system_prompt.strip()
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{base}/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=body,
            )
            _raise_provider_error(resp, "Anthropic")
            data = resp.json()
        blocks = data.get("content") or []
        text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()
        return text, f"anthropic:{model}"

    raise LlmConfigurationError(f"Unsupported VLM provider: {provider}")
