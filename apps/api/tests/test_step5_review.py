from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.review import ReviewDimension
from app.services.review.scanners import check_protected_tokens


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def test_protected_tokens_guardrail_blocks_citation_and_math_mutations() -> None:
    orig = r"Our method reaches 96.4\% accuracy under $\mathcal{L}_2$ loss \citep{song2025}."
    # Safe stylistic polish preserving cite, math, and number
    safe_fix = r"Our approach attains 96.4\% accuracy under $\mathcal{L}_2$ loss \citep{song2025}."
    assert check_protected_tokens(orig, safe_fix, ReviewDimension.DE_AI) == []

    # Unsafe R4 edit that drops citation and changes metric value
    bad_fix = r"Our approach attains 98.0\% accuracy under $\mathcal{L}_1$ loss."
    warnings = check_protected_tokens(orig, bad_fix, ReviewDimension.DE_AI)
    assert len(warnings) >= 3
    assert any("citations" in w.lower() for w in warnings)
    assert any("math" in w.lower() for w in warnings)
    assert any("numeric" in w.lower() for w in warnings)


def test_step5_4d_review_scan_arbitration_and_changelog(
    isolated_client: TestClient,
) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Cross-Model 4D Review Verification",
            "topic": "adversarial academic review and de-ai polishing",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]
    ws = Path(proj["workspace_path"])

    # Seed verified citation + preset template + terminology lock + outline
    bib = """
    @inproceedings{song2025paperorchestra,
      title = {{PaperOrchestra}},
      author = {Yiwen Song},
      booktitle = {ACM KDD},
      year = {2025},
      doi = {10.1145/1000001.1000002}
    }
    """
    imp = isolated_client.post(
        f"/api/projects/{pid}/literature/import-bibtex",
        json={"bibtex_content": bib, "verify_citations": True},
    )
    valid_ck = imp.json()["papers"][0]["citekey"]

    isolated_client.post(
        f"/api/projects/{pid}/writing/template/preset",
        json={"preset_id": "acm_sigconf"},
    )
    isolated_client.put(
        f"/api/projects/{pid}/writing/terminology",
        json={
            "canonical_terms": [
                {
                    "concept": "Proposed Pipeline",
                    "preferred": "PaperFlow",
                    "first_use_expand": False,
                    "forbidden_variants": ["PF-Engine"],
                }
            ],
            "symbols": [],
            "metrics_precision": {},
            "approved": True,
        },
    )
    gen = isolated_client.post(
        f"/api/projects/{pid}/writing/outline/generate",
        json={"use_llm": False},
    ).json()
    outline = gen["outline"]
    outline["approved"] = True
    isolated_client.put(f"/api/projects/{pid}/writing/outline", json=outline)
    pid_1 = outline["sections"][1]["paragraphs"][0]["id"]  # sec1_p1

    # Write a deliberately flawed paragraph triggering ALL 4 dimensions (R1, R2, R3, R4)!
    flawed_text = (
        f"Furthermore, PF-Engine delves into the intricate tapestry of academic writing "
        f"\\citep{{{valid_ck},hallucinated2099}}. "
        "Moreover, it is important to note that our system outperforms all baselines. "
        "Additionally, the method plays a pivotal role --- seamlessly --- across tasks."
    )
    isolated_client.put(
        f"/api/projects/{pid}/writing/paragraphs/{pid_1}",
        json={"latex_text": flawed_text},
    )

    # Run 4D Review Round (lite deterministic scan)
    round_resp = isolated_client.post(
        f"/api/projects/{pid}/review/run",
        json={
            "effort": "lite",
            "dimensions": ["terminology", "logic", "cohesion", "de_ai"],
        },
    )
    assert round_resp.status_code == 200
    r1 = round_resp.json()
    assert r1["round_number"] == 1
    dims_hit = {i["dimension"] for i in r1["issues"]}
    assert dims_hit == {"terminology", "logic", "cohesion", "de_ai"}
    assert r1["metrics"]["ai_cliche_count"] >= 4
    assert r1["metrics"]["ai_density_per_1k"] > 0

    # Accept the R1 forbidden terminology patch (PF-Engine -> PaperFlow) and apply!
    term_issue = next(
        i
        for i in r1["issues"]
        if i["dimension"] == "terminology" and i["suggested_fix"] == "PaperFlow"
    )
    dec = isolated_client.patch(
        f"/api/projects/{pid}/review/rounds/1/issues/{term_issue['id']}",
        json={"status": "accepted"},
    )
    assert dec.status_code == 200

    apply_resp = isolated_client.post(
        f"/api/projects/{pid}/review/rounds/1/apply",
        json={"skip_token_violations": True},
    )
    assert apply_resp.status_code == 200
    apply_data = apply_resp.json()
    assert apply_data["applied_count"] == 1
    assert "PaperFlow" in apply_data["changelog_md"]

    # Confirm 04_draft/manuscript_v1.tex & 05_review/round_1/diff_changelog.md updated on disk!
    manuscript = (ws / "04_draft" / "manuscript_v1.tex").read_text(encoding="utf-8")
    assert "PaperFlow" in manuscript
    assert "PF-Engine" not in manuscript
    assert (ws / "05_review" / "round_1" / "diff_changelog.md").is_file()
