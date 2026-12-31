from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.literature import LiteratureSource, RawCandidatePaper
from app.services.literature.downloader import is_valid_pdf_bytes
from app.services.literature.verifier import (
    deduplicate_and_verify,
    generate_citekey,
    levenshtein_similarity,
    parse_bibtex_entries,
)


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def test_levenshtein_and_citekey_collision_safety() -> None:
    assert levenshtein_similarity("Attention Is All You Need", "attention is all you need!") == 1.0
    assert levenshtein_similarity("Attention Is All You Need", "Attention is All You Ned") >= 0.9
    assert levenshtein_similarity("Graph Neural Networks", "Quantum Entanglement Optics") < 0.4

    keys: set[str] = set()
    k1 = generate_citekey(
        ["Ashish Vaswani", "Noam Shazeer"], 2017, "Attention Is All You Need", keys
    )
    keys.add(k1)
    k2 = generate_citekey(["Ashish Vaswani"], 2017, "Attention Is All You Need", keys)
    assert k1 == "vaswani2017attention"
    assert k2 == "vaswani2017attentiona"


def test_bibtex_parser_handles_nested_braces_and_multi_entries() -> None:
    bib = """
    @inproceedings{vaswani2017attention,
      title = {{Attention Is All You Need}},
      author = {Ashish Vaswani and Noam Shazeer and Niki Parmar},
      booktitle = {Advances in Neural Information Processing Systems (NeurIPS)},
      year = {2017},
      doi = {10.48550/arXiv.1706.03762}
    }
    @article{lecun2015deep,
      title = "Deep learning",
      author = "Yann LeCun and Yoshua Bengio and Geoffrey Hinton",
      journal = "Nature",
      year = 2015,
      doi = "https://doi.org/10.1038/nature14539"
    }
    """
    parsed = parse_bibtex_entries(bib)
    assert len(parsed) == 2
    assert parsed[0].title == "Attention Is All You Need"
    assert parsed[0].year == 2017
    assert parsed[0].doi == "10.48550/arxiv.1706.03762"
    assert len(parsed[0].authors) == 3
    assert parsed[1].doi == "10.1038/nature14539"


@pytest.mark.asyncio
async def test_dedup_merge_and_temporal_cutoff() -> None:
    c1 = RawCandidatePaper(
        title="PaperOrchestra: A Multi-Agent Framework for Automated Paper Writing",
        authors=["Yiwen Song", "Yale Song"],
        year=2025,
        venue="arXiv",
        arxiv_id="2604.05018",
        pdf_url="https://arxiv.org/pdf/2604.05018.pdf",
        source=LiteratureSource.ARXIV,
    )
    c2 = RawCandidatePaper(
        title="PaperOrchestra: A Multi-Agent Framework for Automated Paper Writing",
        authors=["Yiwen Song", "Yale Song", "Tomas Pfister"],
        year=2025,
        venue="ACM Transactions on AI",
        doi="10.1145/1234567.1234568",
        citation_count=42,
        abstract="We present PaperOrchestra, a multi-agent system with 2-stage citation verification.",
        source=LiteratureSource.ACM_DL,
    )
    c_old = RawCandidatePaper(
        title="Legacy Paper Before Cutoff",
        authors=["Old Author"],
        year=2012,
        venue="IEEE",
        doi="10.1109/legacy.2012",
        source=LiteratureSource.IEEE,
    )

    papers, added, merged, filtered = await deduplicate_and_verify(
        existing_papers=[],
        candidates=[c1, c2, c_old],
        year_from=2020,
        verify_citations=True,
    )
    assert added == 1
    assert merged == 1
    assert filtered == 1
    assert len(papers) == 1
    merged_paper = papers[0]
    assert set(merged_paper.sources) == {"arxiv", "acm_dl"}
    assert merged_paper.doi == "10.1145/1234567.1234568"
    assert merged_paper.arxiv_id == "2604.05018"
    assert merged_paper.citation_count == 42
    assert merged_paper.venue == "ACM Transactions on AI"


def test_pdf_magic_byte_validation() -> None:
    assert not is_valid_pdf_bytes(b"<html><body>Login to IEEE Xplore</body></html>" * 50)
    assert not is_valid_pdf_bytes(b"%PDF-1.7 tiny")
    assert is_valid_pdf_bytes(b"%PDF-1.7\n" + b"0" * 2048)


def test_literature_api_workflow_import_triage_decisions_upload(
    isolated_client: TestClient,
) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Multi-Agent Scientific Paper Synthesis",
            "topic": "multi-agent literature review citation verification latex",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]

    # Import BibTeX with verified DOIs
    bib = """
    @inproceedings{song2025paperorchestra,
      title = {{PaperOrchestra: Multi-Agent Literature Review and Citation Verification}},
      author = {Yiwen Song and Tomas Pfister},
      booktitle = {Proceedings of ACM KDD},
      year = {2025},
      doi = {10.1145/0000001.0000002},
      abstract = {Multi-agent literature review with citation verification and LaTeX drafting.}
    }
    @article{smith2021unrelated,
      title = {Deep Sea Hydrothermal Vent Chemistry},
      author = {Jane Smith},
      journal = {Marine Science},
      year = {2021},
      doi = {10.1000/marine.2021}
    }
    """
    imp = isolated_client.post(
        f"/api/projects/{pid}/literature/import-bibtex",
        json={"bibtex_content": bib, "verify_citations": True},
    )
    assert imp.status_code == 200
    assert imp.json()["added_count"] == 2

    # Run deterministic triage matrix
    triage = isolated_client.post(
        f"/api/projects/{pid}/literature/triage",
        json={"use_llm": False},
    )
    assert triage.status_code == 200
    triage_papers = triage.json()["papers"]
    assert triage_papers[0]["citekey"].startswith("song2025")
    assert triage_papers[0]["triage_score"] >= triage_papers[1]["triage_score"]

    core_key = triage_papers[0]["citekey"]
    unrelated_key = triage_papers[1]["citekey"]

    # HITL Gate 1 decisions
    dec = isolated_client.patch(
        f"/api/projects/{pid}/literature/decisions",
        json={"decisions": {core_key: "approved", unrelated_key: "rejected"}},
    )
    assert dec.status_code == 200

    # Export references.bib should exclude rejected paper
    bib_resp = isolated_client.get(f"/api/projects/{pid}/literature/bibtex")
    assert bib_resp.status_code == 200
    assert core_key in bib_resp.text
    assert unrelated_key not in bib_resp.text

    # Reject fake HTML upload masquerading as PDF
    bad_upload = isolated_client.post(
        f"/api/projects/{pid}/literature/{core_key}/upload-pdf",
        files={"file": ("paywall.pdf", b"<html>Paywall</html>" * 100, "application/pdf")},
    )
    assert bad_upload.status_code == 400

    # Accept genuine PDF upload
    good_pdf = b"%PDF-1.7\n%mock pdf content\n" + b"X" * 2048
    good_upload = isolated_client.post(
        f"/api/projects/{pid}/literature/{core_key}/upload-pdf",
        files={"file": ("paper.pdf", good_pdf, "application/pdf")},
    )
    assert good_upload.status_code == 200
    assert good_upload.json()["status"] == "downloaded"
    assert good_upload.json()["pdf_local_path"] == f"raw_pdfs/{core_key}.pdf"

    # Verify disk file exists
    ws = Path(proj["workspace_path"])
    assert (ws / "01_literature" / "raw_pdfs" / f"{core_key}.pdf").is_file()

    # Delete paper removes disk PDF too
    rem = isolated_client.delete(f"/api/projects/{pid}/literature/{core_key}")
    assert rem.status_code == 200
    assert not (ws / "01_literature" / "raw_pdfs" / f"{core_key}.pdf").exists()
