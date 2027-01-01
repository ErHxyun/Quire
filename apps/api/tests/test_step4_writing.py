from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def _make_acm_template_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("acmart.cls", "% mock ACM acmart class\n")
        zf.writestr("ACM-Reference-Format.bst", "% mock ACM bib style\n")
        zf.writestr(
            "sample-sigconf.tex",
            "\\documentclass[sigconf]{acmart}\n"
            "\\usepackage{booktabs}\n"
            "\\usepackage{graphicx}\n"
            "\\begin{document}\n"
            "\\begin{CCSXML}\\end{CCSXML}\n"
            "\\keywords{agentic workflows, latex}\n"
            "\\bibliographystyle{ACM-Reference-Format}\n"
            "\\bibliography{references}\n"
            "\\end{document}\n",
        )
    return buf.getvalue()


def test_step4_template_gate_and_paragraph_by_paragraph_drafting(
    isolated_client: TestClient,
) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Paragraph-Level Agentic LaTeX Synthesis",
            "topic": "structured academic writing with terminology locks",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]
    ws = Path(proj["workspace_path"])

    # Seed one verified BibTeX entry in W1
    bib = """
    @inproceedings{song2025paperorchestra,
      title = {{PaperOrchestra: Multi-Agent Paper Writing}},
      author = {Yiwen Song and Tomas Pfister},
      booktitle = {ACM KDD},
      year = {2025},
      doi = {10.1145/1000001.1000002}
    }
    """
    imp = isolated_client.post(
        f"/api/projects/{pid}/literature/import-bibtex",
        json={"bibtex_content": bib, "verify_citations": True},
    )
    assert imp.status_code == 200
    valid_ck = imp.json()["papers"][0]["citekey"]

    # Pre-Writing Gate: outlining MUST be blocked before a venue template is uploaded/selected
    blocked = isolated_client.post(
        f"/api/projects/{pid}/writing/outline/generate",
        json={"use_llm": False},
    )
    assert blocked.status_code == 400
    assert "template" in blocked.json()["detail"].lower()

    # Upload real ACM Overleaf template ZIP in W4.0
    up = isolated_client.post(
        f"/api/projects/{pid}/writing/template/upload",
        files={"file": ("acm-sigconf.zip", _make_acm_template_zip(), "application/zip")},
    )
    assert up.status_code == 200
    tpl = up.json()
    assert tpl["document_class"] == "acmart"
    assert tpl["columns"] == 2
    assert tpl["single_col_width_in"] == 3.33
    assert tpl["citation_command"] == r"\citep"
    assert "CCSXML" in tpl["required_blocks"]
    assert (ws / "00_template" / "raw" / "acmart.cls").is_file()

    # Save custom writing_prompt.md + terminology lock with forbidden variant
    isolated_client.put(
        f"/api/projects/{pid}/writing/prompt",
        json={
            "writing_prompt_md": "# Custom ACM Prompt\nWrite crisp paragraphs.",
            "experiment_notes_md": "OurMethod achieves 96.4% precision.",
        },
    )
    lock_resp = isolated_client.put(
        f"/api/projects/{pid}/writing/terminology",
        json={
            "canonical_terms": [
                {
                    "concept": "System Name",
                    "preferred": "PaperFlow",
                    "first_use_expand": False,
                    "forbidden_variants": ["PF-System"],
                }
            ],
            "symbols": [{"symbol": "\\mathcal{C}", "meaning": "Corpus", "domain": "Set"}],
            "metrics_precision": {"F1": 2},
            "approved": True,
        },
    )
    assert lock_resp.status_code == 200

    # Generate granular paragraph-by-paragraph outline
    gen = isolated_client.post(
        f"/api/projects/{pid}/writing/outline/generate",
        json={"use_llm": False},
    )
    assert gen.status_code == 200
    outline = gen.json()["outline"]
    assert len(outline["sections"]) >= 6
    first_para_id = outline["sections"][3]["paragraphs"][0]["id"]  # sec3_p1 (Methodology)

    # HITL Gate 2: drafting before approving outline must be rejected by default
    blocked_draft = isolated_client.post(
        f"/api/projects/{pid}/writing/paragraphs/{first_para_id}/draft",
        json={"use_llm": False},
    )
    assert blocked_draft.status_code == 400

    # Approve HITL Gate 2
    outline["approved"] = True
    app_resp = isolated_client.put(f"/api/projects/{pid}/writing/outline", json=outline)
    assert app_resp.status_code == 200

    # Draft STRICTLY ONE paragraph at a time via draft-next (Methodology P1 first due to writing_order=1)
    next1 = isolated_client.post(
        f"/api/projects/{pid}/writing/paragraphs/draft-next",
        json={"use_llm": False},
    )
    assert next1.status_code == 200
    p1 = next1.json()["paragraph"]
    assert p1["id"] == first_para_id
    assert p1["status"] == "drafted"
    assert "PaperFlow" in p1["latex_text"]

    # Confirm ONLY 1 paragraph was drafted (not the entire paper!)
    ws_after_1 = isolated_client.get(f"/api/projects/{pid}/writing").json()
    drafted_count = sum(
        1
        for s in ws_after_1["outline"]["sections"]
        for p in s["paragraphs"]
        if p["latex_text"].strip()
    )
    assert drafted_count == 1

    # Draft second paragraph via draft-next -> advances cleanly to Methodology P2
    next2 = isolated_client.post(
        f"/api/projects/{pid}/writing/paragraphs/draft-next",
        json={"use_llm": False},
    )
    assert next2.status_code == 200
    assert next2.json()["paragraph"]["id"] != first_para_id

    # Manual edit triggering instant Pre-Lint (unknown citekey + forbidden variant + unescaped %)
    lint_resp = isolated_client.put(
        f"/api/projects/{pid}/writing/paragraphs/{first_para_id}",
        json={
            "latex_text": (
                f"PF-System improves F1 by 12% over \\citep{{{valid_ck},ghost2099fake}}."
            )
        },
    )
    assert lint_resp.status_code == 200
    warnings = lint_resp.json()["paragraph"]["lint_warnings"]
    assert any("ghost2099fake" in w for w in warnings)
    assert any("PF-System" in w for w in warnings)
    assert any("%" in w for w in warnings)

    # Verify section .tex and manuscript_v1.tex were written to disk
    assert (ws / "04_draft" / "sections" / "03_methodology.tex").is_file()
    assert (ws / "04_draft" / "manuscript_v1.tex").is_file()


def test_elsevier_elsarticle_zip_parsing_and_frontmatter_export(tmp_path: Path) -> None:
    from app.schemas.export import AuthorMetadata, ExportMetadataConfig
    from app.services.export.packager import render_overleaf_main_tex
    from app.services.writing.template_parser import extract_and_parse_template_zip

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("elsarticle.cls", "% elsarticle class\n")
        zf.writestr("elsarticle-num.bst", "% numeric bst\n")
        # Shorter boilerplate sample that should NOT beat the active multi-file entry
        zf.writestr(
            "elsarticle-template-num.tex",
            "\\documentclass[preprint,12pt]{elsarticle}\n"
            "\\journal{Nuclear Physics B}\n"
            "\\begin{document}\n\\title{Article Title}\n\\end{document}\n",
        )
        # Actual Smart Health manuscript entry with comments & \input
        zf.writestr(
            "elsarticle-template-harv.tex",
            "%% \\documentclass[authoryear,preprint,review,12pt]{elsarticle}\n"
            "\\documentclass[preprint,12pt]{elsarticle}\n"
            "\\journal{Smart Health}\n"
            "% \\journal{Nuclear Physics B}\n"
            "\\usepackage{amsmath}\n"
            "\\usepackage{amssymb}\n"
            "% \\citep{commented_example}\n"
            "\\begin{document}\n"
            "\\begin{frontmatter}\n"
            "\\title{Closed-Loop Mental Health Intelligence}\n"
            "\\begin{keyword} Mental Health \\end{keyword}\n"
            "\\end{frontmatter}\n"
            "\\input{sections/intro}\n"
            "%% \\bibliographystyle{elsarticle-harv}\n"
            "\\bibliographystyle{elsarticle-num}\n"
            "\\bibliography{refs/main}\n"
            "\\end{document}\n",
        )
        zf.writestr("sections/intro.tex", "\\section{Introduction}\nHello.\n")

    profile = extract_and_parse_template_zip(tmp_path / "tpl", buf.getvalue())
    assert profile.preset_id == "elsevier_elsarticle"
    assert profile.document_class == "elsarticle"
    assert profile.journal_name == "Smart Health"
    assert profile.main_tex_sample == "elsarticle-template-harv.tex"
    assert profile.bib_style == "elsarticle-num"
    assert profile.citation_command == r"\cite"
    assert profile.columns == 1

    main_tex = render_overleaf_main_tex(
        ExportMetadataConfig(
            title="Closed-Loop Mental Health Intelligence",
            authors=[AuthorMetadata(name="Xiyun Hu", affiliation="UNC", email="huxiyun@unc.edu")],
            keywords=["Mental Health", "Digital Phenotyping"],
        ),
        profile,
        None,
    )
    assert r"\journal{Smart Health}" in main_tex
    assert r"\begin{frontmatter}" in main_tex
    assert r"\end{frontmatter}" in main_tex
    assert r"\begin{keyword}" in main_tex
    assert r"\sep" in main_tex
    assert r"\maketitle" not in main_tex
    assert r"\usepackage{natbib}" not in main_tex
    assert r"\bibliographystyle{elsarticle-num}" in main_tex
