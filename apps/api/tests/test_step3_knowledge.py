from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MINERU_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def _make_pdf_bytes(title: str, body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((54, 72), f"{title}\n\n{body}", fontsize=11)
    raw = doc.tobytes()
    doc.close()
    return raw


def test_step3_dual_layer_kb_end_to_end(isolated_client: TestClient) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Grounded Scientific Synthesis Study",
            "topic": "multi-agent citation verification and structured literature cards",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]
    ws = Path(proj["workspace_path"])

    # Seed 2 papers in W1 + upload real PDFs + parse in W2
    bib = """
    @inproceedings{song2025paperorchestra,
      title = {{PaperOrchestra: Multi-Agent Paper Writing}},
      author = {Yiwen Song and Tomas Pfister},
      booktitle = {ACM KDD},
      year = {2025},
      doi = {10.1145/1000001.1000002}
    }
    @article{skarlinski2024paperqa,
      title = {{PaperQA2: Verbatim Evidence Retrieval for Science}},
      author = {Michael Skarlinski and Andrew White},
      journal = {Nature Machine Intelligence},
      year = {2024},
      doi = {10.1038/s42256-024-00001-x}
    }
    """
    imp = isolated_client.post(
        f"/api/projects/{pid}/literature/import-bibtex",
        json={"bibtex_content": bib, "verify_citations": True},
    )
    assert imp.status_code == 200
    keys = [p["citekey"] for p in imp.json()["papers"]]
    assert len(keys) == 2

    pdf_contents = [
        (
            "PaperOrchestra: Multi-Agent Paper Writing",
            (
                "1. Introduction\n"
                "Automated paper drafting suffers from severe citation hallucinations across baselines. "
                "We propose a two-stage verification gate using Canonical Notation Registries (CNR) and "
                "Levenshtein matching to eliminate fabricated citations.\n\n"
                "2. Experiments\n"
                "Our framework achieves 96.8% citation precision and reduces terminology drift by 74.5%.\n\n"
                "3. Limitations\n"
                "A key limitation is sensitivity to low-quality scanned PDF inputs.\n"
            ),
        ),
        (
            "PaperQA2: Verbatim Evidence Retrieval for Science",
            (
                "1. Introduction\n"
                "Existing scientific RAG systems lack verbatim provenance checking across long corpora. "
                "We introduce Quote-Grounded Verification (QGV) to cross-check every numerical claim.\n\n"
                "2. Results\n"
                "PaperQA2 outperforms human PhD baselines by 12.4% accuracy on LitQA benchmarks.\n\n"
                "3. Limitations\n"
                "High latency overhead remains a constraint on large multi-hundred paper collections.\n"
            ),
        ),
    ]
    for ck, (title, body) in zip(keys, pdf_contents, strict=True):
        up = isolated_client.post(
            f"/api/projects/{pid}/literature/{ck}/upload-pdf",
            files={"file": (f"{ck}.pdf", _make_pdf_bytes(title, body), "application/pdf")},
        )
        assert up.status_code == 200

    ocr_run = isolated_client.post(
        f"/api/projects/{pid}/ocr/run",
        json={"engine": "pymupdf_local"},
    )
    assert ocr_run.status_code == 200
    assert ocr_run.json()["succeeded_count"] == 2

    # W3: Extract isolated per-paper cards (requesting notebooklm_bridge with allow_fallback=True)
    ext = isolated_client.post(
        f"/api/projects/{pid}/knowledge/extract",
        json={"engine": "notebooklm_bridge", "allow_fallback": True},
    )
    assert ext.status_code == 200
    ext_data = ext.json()
    assert ext_data["succeeded_count"] == 2
    assert len(ext_data["cards"]) == 2

    # Verify cards/{citekey}.md and verified verbatim quotes exist on disk
    for card in ext_data["cards"]:
        ck = card["citekey"]
        assert (ws / "03_knowledge_base" / "cards" / f"{ck}.md").is_file()
        assert len(card["core_innovations"]) >= 1
        assert len(card["evidence"]) >= 1
        assert any(ev["quote_verified_in_source"] for ev in card["evidence"])

    # Edit one card manually
    first_key = ext_data["cards"][0]["citekey"]
    edited_md = ext_data["cards"][0]["markdown"] + "\n## Manual Note\nKey baseline for Sec 2.\n"
    save_card = isolated_client.put(
        f"/api/projects/{pid}/knowledge/cards/{first_key}",
        json={"markdown": edited_md},
    )
    assert save_card.status_code == 200
    assert "Manual Note" in save_card.json()["markdown"]

    # Layer B Synthesis: matrix, research gaps, claim-evidence map, glossary, research_wiki
    synth = isolated_client.post(
        f"/api/projects/{pid}/knowledge/synthesize",
        json={"use_llm": False},
    )
    assert synth.status_code == 200
    synth_data = synth.json()
    assert f"`@{keys[0]}`" in synth_data["comparison_matrix_md"]
    assert f"`@{keys[1]}`" in synth_data["comparison_matrix_md"]
    assert len(synth_data["claim_evidence_map"]) >= 2
    assert len(synth_data["glossary_candidates"]) >= 1
    assert (ws / "03_knowledge_base" / "synthesis" / "comparison_matrix.md").is_file()
    assert (ws / "03_knowledge_base" / "synthesis" / "claim_evidence_map.json").is_file()
    assert (ws / "03_knowledge_base" / "glossary_candidates.yaml").is_file()

    # Save persistent Research Wiki
    wiki_resp = isolated_client.put(
        f"/api/projects/{pid}/knowledge/wiki",
        json={"markdown": "# Research Wiki\n\nConfirmed CNR + QGV as dual core pillars.\n"},
    )
    assert wiki_resp.status_code == 200
    assert "CNR + QGV" in wiki_resp.json()["research_wiki_md"]

    # Grounded Q&A query across knowledge base
    qa = isolated_client.post(
        f"/api/projects/{pid}/knowledge/query",
        json={"question": "What citation precision and limitations are reported?"},
    )
    assert qa.status_code == 200
    assert len(qa.json()["cited_citekeys"]) >= 1
    assert len(qa.json()["supporting_evidence"]) >= 1
