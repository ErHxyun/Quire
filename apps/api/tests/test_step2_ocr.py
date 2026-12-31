from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.ocr.cleaner import (
    clean_academic_markdown,
    evaluate_ocr_quality,
    rewrite_image_links,
    split_body_and_references,
)


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    for key in ("MINERU_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def _make_sample_academic_pdf() -> bytes:
    """Create a realistic 2-page PDF with headings, math text, and References section."""
    doc = pymupdf.open()
    page1 = doc.new_page()
    page1.insert_text(
        (54, 72),
        "Adaptive Graph Retrieval for Scientific Paper Synthesis\n\n"
        "1. Introduction\n"
        "Large language models have rapidly transformed scientific discovery. However, "
        "automated paper drafting frequently suffers from citation hallucinations, cross-section "
        "terminology drift, and shallow synthesis across multi-document corpora. In this work, "
        "we propose an end-to-end agentic retrieval framework that enforces canonical notation "
        "registries and two-stage bibliographic verification prior to manuscript generation.\n\n"
        "2. Methodology\n"
        "Given a set of candidate papers C and a research topic q, our pipeline computes a "
        "grounded relevance score combining lexical overlap, citation impact, and semantic alignment. "
        "Each verified paper is decomposed into an isolated reading card to prevent cross-paper "
        "blending during retrieval-augmented synthesis. Experimental evaluations across three "
        "computer science benchmarks demonstrate substantial gains in factual precision, citation "
        "recall, and structural coherence compared to monolithic drafting baselines.\n",
        fontsize=11,
    )
    page2 = doc.new_page()
    page2.insert_text(
        (54, 72),
        "3. Experimental Results\n"
        "Table 1 summarizes precision and recall across ACM and IEEE benchmarks. Our system "
        "achieves 96.4% citation validity and reduces terminology inconsistencies by 78.2%.\n\n"
        "References\n"
        "[1] A. Vaswani et al. Attention Is All You Need. NeurIPS, 2017.\n"
        "[2] Y. Song et al. PaperOrchestra: Automated AI Research Paper Writing. 2025.\n",
        fontsize=11,
    )
    data = doc.tobytes()
    doc.close()
    return data


def test_markdown_cleaner_and_reference_split() -> None:
    raw = (
        "arXiv:2501.01234v2 [cs.CL] 10 Jan 2025\n"
        "# Introduction\n\n"
        "We analyze an efficient algo-\nrithm with references to earlier work.\n"
        "1\n\n\n\n"
        "## Method\n"
        "Loss is defined as $L = \\sum_i x_i^2$.\n"
        "$$\\mathcal{J}(\\theta) = \\mathbb{E}[L]$$\n\n"
        "| Model | F1 |\n| --- | --- |\n| Ours | 95.2 |\n\n"
        "## References\n"
        "[1] Vaswani et al. 2017.\n"
    )
    cleaned = clean_academic_markdown(raw)
    assert "algorithm" in cleaned
    assert "arXiv:2501" not in cleaned
    assert "\n1\n" not in cleaned

    body, refs, stripped = split_body_and_references(cleaned)
    assert stripped is True
    assert "## Method" in body
    assert "[1] Vaswani" not in body
    assert "[1] Vaswani" in refs

    rewritten = rewrite_image_links("See ![fig](C:/tmp/out/fig1.png)", ["fig1.png"])
    assert "![fig](images/fig1.png)" in rewritten

    report = evaluate_ocr_quality(
        markdown=cleaned,
        page_count=1,
        image_count=1,
        references_stripped=stripped,
        engine_requested="mineru_api",
        engine_used="pymupdf_local",
    )
    assert report.formula_count == 2
    assert report.unbalanced_math_lines == 0
    assert report.table_count == 1
    assert report.references_stripped is True


def test_ocr_end_to_end_parse_pdf_stream_and_manual_edit(
    isolated_client: TestClient,
) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "OCR Pipeline Verification",
            "topic": "scientific document OCR markdown conversion",
            "venue_template": "IEEE Conference (IEEEtran)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]

    # Seed 1 paper in W1 and upload a real 2-page generated PDF
    bib = """
    @inproceedings{chen2025adaptive,
      title = {{Adaptive Graph Retrieval for Scientific Paper Synthesis}},
      author = {Wei Chen and Alex Rivera},
      booktitle = {Proceedings of ACM SIGMOD},
      year = {2025},
      doi = {10.1145/9999999.1111111}
    }
    """
    imp = isolated_client.post(
        f"/api/projects/{pid}/literature/import-bibtex",
        json={"bibtex_content": bib, "verify_citations": True},
    )
    assert imp.status_code == 200
    citekey = imp.json()["papers"][0]["citekey"]

    pdf_bytes = _make_sample_academic_pdf()
    up = isolated_client.post(
        f"/api/projects/{pid}/literature/{citekey}/upload-pdf",
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 200

    # List OCR queue -> 1 pending PDF
    queue = isolated_client.get(f"/api/projects/{pid}/ocr")
    assert queue.status_code == 200
    assert len(queue.json()) == 1
    assert queue.json()[0]["status"] == "pending"

    # Run OCR requesting mineru_api with fallback_to_local=True (since no key in test env)
    run = isolated_client.post(
        f"/api/projects/{pid}/ocr/run",
        json={"engine": "mineru_api", "fallback_to_local": True},
    )
    assert run.status_code == 200
    run_data = run.json()
    assert run_data["succeeded_count"] == 1
    assert run_data["failed_count"] == 0

    # Inspect parsed document detail
    detail_resp = isolated_client.get(f"/api/projects/{pid}/ocr/{citekey}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["status"] == "completed"
    assert detail["quality"]["engine_used"] == "pymupdf_local"
    assert detail["quality"]["page_count"] == 2
    assert detail["quality"]["references_stripped"] is True
    assert "Adaptive Graph Retrieval" in detail["markdown"]
    assert "Vaswani" not in detail["body_markdown"]
    assert "Vaswani" in detail["references_markdown"]

    # Verify original PDF streaming endpoint for left split-pane viewer
    pdf_resp = isolated_client.get(f"/api/projects/{pid}/ocr/{citekey}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content[:5] == b"%PDF-"

    # Verify manual Markdown edit save & re-evaluation
    edited = detail["markdown"] + "\nAdded equation: $$E = mc^2$$\n"
    save_resp = isolated_client.put(
        f"/api/projects/{pid}/ocr/{citekey}/markdown",
        json={"markdown": edited},
    )
    assert save_resp.status_code == 200
    assert save_resp.json()["quality"]["formula_count"] >= 1
    assert "E = mc^2" in save_resp.json()["markdown"]
