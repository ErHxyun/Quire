from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_repo_root
from app.main import app


def test_default_repo_root_points_to_monorepo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESEARCH_WORKFLOW_ROOT", raising=False)
    root = get_repo_root()
    assert (root / "apps" / "api").is_dir()
    assert (root / "apps" / "web").is_dir()
    assert (root / "data").is_dir()


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    # Ensure clean secret env in tests
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def test_health_and_defaults(isolated_client: TestClient) -> None:
    resp = isolated_client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["default_models"]["writer"] == "gemini-4-neon"
    assert body["default_models"]["reviewer_gpt"] == "gpt-6.3-astra"
    assert body["default_models"]["reviewer_claude"] == "claude-opus-5-6"
    assert "keirolabs" in body["configured_providers"]


def test_project_lifecycle_and_workspace_scaffold(
    isolated_client: TestClient, tmp_path: Path
) -> None:
    create_resp = isolated_client.post(
        "/api/projects",
        json={
            "title": "Adaptive Graph Retrieval for Scientific Synthesis",
            "topic": "Multi-agent retrieval augmented paper drafting",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
            "description": "Step 0 acceptance test project",
        },
    )
    assert create_resp.status_code == 201
    project = create_resp.json()
    pid = project["id"]
    assert project["language"] == "en"
    assert len(project["stages"]) == 8

    # Verify physical workspace folders exist on disk
    ws = Path(project["workspace_path"])
    assert ws.exists()
    for folder in (
        "00_template",
        "01_literature/raw_pdfs",
        "02_parsed_md",
        "03_knowledge_base/cards",
        "03_knowledge_base/synthesis",
        "04_draft/sections",
        "05_review",
        "06_figures/pdf",
        "07_export",
    ):
        assert (ws / folder).is_dir()

    assert (ws / "04_draft" / "writing_prompt.md").is_file()
    assert (ws / "04_draft" / "terminology_lock.yaml").is_file()

    # Verify workspace listing API
    tree_resp = isolated_client.get(f"/api/projects/{pid}/workspace")
    assert tree_resp.status_code == 200
    folders = tree_resp.json()["folders"]
    assert len(folders) == 8

    # Trigger SSE ping pipeline & verify event history persistence
    ping_resp = isolated_client.post(f"/api/projects/{pid}/ping-pipeline")
    assert ping_resp.status_code == 200
    assert len(ping_resp.json()) == 5

    hist_resp = isolated_client.get(f"/api/projects/{pid}/events/history")
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()) >= 6  # init event + 5 ping events

    # Delete project cleanly
    del_resp = isolated_client.delete(f"/api/projects/{pid}")
    assert del_resp.status_code == 204
    assert not ws.exists()


def test_settings_update_and_secret_masking(isolated_client: TestClient) -> None:
    update_resp = isolated_client.put(
        "/api/settings",
        json={
            "writer_model": "gemini-neon",
            "reviewer_gpt_model": "gpt-6.3-astra",
            "reviewer_claude_model": "claude-opus-5.5",
            "ocr_provider": "mistral_ocr",
            "secrets": {
                "OPENAI_API_KEY": "sk-test-1234567890abcd",
                "ANTHROPIC_API_KEY": "sk-ant-9876543210wxyz",
            },
        },
    )
    assert update_resp.status_code == 200
    data = update_resp.json()
    assert data["ocr_provider"] == "mistral_ocr"
    assert data["secrets"]["OPENAI_API_KEY"]["is_set"] is True
    assert "1234567890" not in data["secrets"]["OPENAI_API_KEY"]["masked"]
    assert data["secrets"]["OPENAI_API_KEY"]["masked"].endswith("abcd")

    # Clear secret explicitly
    clear_resp = isolated_client.put(
        "/api/settings",
        json={"secrets": {"OPENAI_API_KEY": "__CLEAR__"}},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["secrets"]["OPENAI_API_KEY"]["is_set"] is False
