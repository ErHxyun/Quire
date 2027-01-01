from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values, set_key

from app.schemas.models import SecretStatus, SettingsReadResponse, SettingsUpdateRequest

SECRET_KEYS: tuple[str, ...] = (
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "MINERU_API_KEY",
    "MISTRAL_API_KEY",
    "SEMANTIC_SCHOLAR_API_KEY",
    "IEEE_XPLORE_API_KEY",
    "NCBI_API_KEY",
    "KEIROLABS_API_KEY",
)

SETTING_DEFAULTS: dict[str, str] = {
    "API_HOST": "127.0.0.1",
    "API_PORT": "8000",
    "CORS_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000",
    "CORS_ORIGIN_REGEX": r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    "DATA_DIR": "data",
    "STUDIO_ACCESS_TOKEN": "",
    "DEFAULT_LANGUAGE": "en",
    "WRITER_MODEL": "gemini-4-neon",
    "REVIEWER_GPT_MODEL": "gpt-6.3-astra",
    "REVIEWER_CLAUDE_MODEL": "claude-opus-5-6",
    "R1_TERMINOLOGY_MODEL": "openai:gpt-6.3-astra",
    "R2_LOGIC_MODEL": "anthropic:claude-opus-5-6",
    "R3_COHESION_MODEL": "anthropic:claude-opus-5-6",
    "R4_DE_AI_MODEL": "openai:gpt-6.3-astra",
    "ARBITRATOR_MODEL": "anthropic:claude-opus-5-6",
    "VLM_QA_MODEL": "gemini:gemini-4-neon",
    "GEMINI_BASE_URL": "",
    "OPENAI_BASE_URL": "",
    "ANTHROPIC_BASE_URL": "",
    "OCR_PROVIDER": "mineru_api",
    "READER_ENGINE": "notebooklm_bridge",
    "UNPAYWALL_EMAIL": "",
    "AGENT_FIGURE_GALLERY_ROOT": "vendor/AgentFigureGallery",
    "AFG_PROFILE_DIR": "data/afg_profile",
}

FIELD_TO_ENV: dict[str, str] = {
    "default_language": "DEFAULT_LANGUAGE",
    "writer_model": "WRITER_MODEL",
    "reviewer_gpt_model": "REVIEWER_GPT_MODEL",
    "reviewer_claude_model": "REVIEWER_CLAUDE_MODEL",
    "r1_terminology_model": "R1_TERMINOLOGY_MODEL",
    "r2_logic_model": "R2_LOGIC_MODEL",
    "r3_cohesion_model": "R3_COHESION_MODEL",
    "r4_de_ai_model": "R4_DE_AI_MODEL",
    "arbitrator_model": "ARBITRATOR_MODEL",
    "vlm_qa_model": "VLM_QA_MODEL",
    "gemini_base_url": "GEMINI_BASE_URL",
    "openai_base_url": "OPENAI_BASE_URL",
    "anthropic_base_url": "ANTHROPIC_BASE_URL",
    "ocr_provider": "OCR_PROVIDER",
    "reader_engine": "READER_ENGINE",
    "unpaywall_email": "UNPAYWALL_EMAIL",
    "agent_figure_gallery_root": "AGENT_FIGURE_GALLERY_ROOT",
    "afg_profile_dir": "AFG_PROFILE_DIR",
}


def get_repo_root() -> Path:
    override = os.environ.get("RESEARCH_WORKFLOW_ROOT")
    if override:
        return Path(override).resolve()
    # apps/api/app/core/config.py -> parents[4] is repo root
    return Path(__file__).resolve().parents[4]


def get_env_path() -> Path:
    override = os.environ.get("ENV_FILE_PATH", "").strip()
    if override:
        return Path(override).resolve()
    return get_repo_root() / ".env"


def _load_merged_env() -> dict[str, str]:
    merged = dict(SETTING_DEFAULTS)
    env_path = get_env_path()
    if env_path.exists():
        file_values = dotenv_values(env_path)
        for k, v in file_values.items():
            if v is not None:
                merged[k] = v
    for k in list(SETTING_DEFAULTS.keys()) + list(SECRET_KEYS):
        if k in os.environ and os.environ[k] != "":
            merged[k] = os.environ[k]
    return merged


def get_setting(key: str) -> str:
    return _load_merged_env().get(key, SETTING_DEFAULTS.get(key, ""))


def get_data_dir() -> Path:
    raw = Path(get_setting("DATA_DIR"))
    if raw.is_absolute():
        return raw
    return (get_repo_root() / raw).resolve()


def get_workspaces_dir() -> Path:
    path = get_data_dir() / "workspaces"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_cors_origins() -> list[str]:
    raw = get_setting("CORS_ORIGINS")
    return [o.strip() for o in raw.split(",") if o.strip()]


def get_cors_origin_regex() -> str | None:
    raw = get_setting("CORS_ORIGIN_REGEX").strip()
    return raw or None


def mask_secret(value: str) -> SecretStatus:
    cleaned = (value or "").strip()
    if not cleaned:
        return SecretStatus(is_set=False, masked="")
    if len(cleaned) <= 8:
        return SecretStatus(is_set=True, masked="•" * len(cleaned))
    return SecretStatus(is_set=True, masked=f"{cleaned[:4]}••••{cleaned[-4:]}")


def read_settings() -> SettingsReadResponse:
    env = _load_merged_env()
    secrets = {k: mask_secret(env.get(k, "")) for k in SECRET_KEYS}
    return SettingsReadResponse(
        default_language=env["DEFAULT_LANGUAGE"],
        writer_model=env["WRITER_MODEL"],
        reviewer_gpt_model=env["REVIEWER_GPT_MODEL"],
        reviewer_claude_model=env["REVIEWER_CLAUDE_MODEL"],
        r1_terminology_model=env["R1_TERMINOLOGY_MODEL"],
        r2_logic_model=env["R2_LOGIC_MODEL"],
        r3_cohesion_model=env["R3_COHESION_MODEL"],
        r4_de_ai_model=env["R4_DE_AI_MODEL"],
        arbitrator_model=env["ARBITRATOR_MODEL"],
        vlm_qa_model=env["VLM_QA_MODEL"],
        gemini_base_url=env["GEMINI_BASE_URL"],
        openai_base_url=env["OPENAI_BASE_URL"],
        anthropic_base_url=env["ANTHROPIC_BASE_URL"],
        ocr_provider=env["OCR_PROVIDER"],
        reader_engine=env["READER_ENGINE"],
        unpaywall_email=env["UNPAYWALL_EMAIL"],
        agent_figure_gallery_root=env["AGENT_FIGURE_GALLERY_ROOT"],
        afg_profile_dir=env["AFG_PROFILE_DIR"],
        secrets=secrets,
    )


def update_settings(payload: SettingsUpdateRequest) -> SettingsReadResponse:
    env_path = get_env_path()
    if not env_path.exists():
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_text("# Local Research Workflow Studio environment\n", encoding="utf-8")

    data = payload.model_dump(exclude_none=True)
    for field_name, env_key in FIELD_TO_ENV.items():
        if field_name in data:
            val = str(data[field_name]).strip()
            set_key(str(env_path), env_key, val, quote_mode="never")
            os.environ[env_key] = val

    if payload.secrets:
        for secret_key, raw_val in payload.secrets.items():
            if secret_key not in SECRET_KEYS:
                continue
            cleaned = raw_val.strip()
            if cleaned == "__CLEAR__":
                set_key(str(env_path), secret_key, "", quote_mode="never")
                os.environ.pop(secret_key, None)
            elif cleaned:
                set_key(str(env_path), secret_key, cleaned, quote_mode="never")
                os.environ[secret_key] = cleaned

    return read_settings()
