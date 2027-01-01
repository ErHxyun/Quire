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
    monkeypatch.setenv("AFG_PROFILE_DIR", str(tmp_path / "data" / "afg_profile"))
    monkeypatch.delenv("STUDIO_ACCESS_TOKEN", raising=False)
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def _make_acm_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("acmart.cls", "% ACM class\n")
        zf.writestr("ACM-Reference-Format.bst", "% ACM bib style\n")
        zf.writestr(
            "sample-sigconf.tex",
            "\\documentclass[sigconf]{acmart}\n\\begin{document}\\end{document}\n",
        )
    return buf.getvalue()


def test_step7_overleaf_zip_export_acm_and_ieee(isolated_client: TestClient) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Overleaf Ready Research Pipeline",
            "topic": "automated scientific paper drafting, latex export",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]

    # 1. Verified citation in W1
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
    ck = imp.json()["papers"][0]["citekey"]

    # 2. Upload real ACM template ZIP (W4.0)
    isolated_client.post(
        f"/api/projects/{pid}/writing/template/upload",
        files={"file": ("acm.zip", _make_acm_zip(), "application/zip")},
    )

    # 3. Generate outline, approve Gate 2, draft Abstract + Methodology paragraph referencing cite & fig
    outline = isolated_client.post(
        f"/api/projects/{pid}/writing/outline/generate",
        json={"use_llm": False},
    ).json()["outline"]
    outline["approved"] = True
    isolated_client.put(f"/api/projects/{pid}/writing/outline", json=outline)

    abs_id = outline["sections"][0]["paragraphs"][0]["id"]
    sec3_id = outline["sections"][3]["paragraphs"][0]["id"]
    isolated_client.put(
        f"/api/projects/{pid}/writing/paragraphs/{abs_id}",
        json={"latex_text": f"We present an automated LaTeX studio building on \\citep{{{ck}}}."},
    )
    isolated_client.put(
        f"/api/projects/{pid}/writing/paragraphs/{sec3_id}",
        json={
            "latex_text": (
                f"Figure~\\ref{{fig1_overview}} details our pipeline verified against \\citep{{{ck}}}."
            )
        },
    )

    # 4. Render real Vector PDF figure for fig1_overview in W6
    gen_fig = isolated_client.post(
        f"/api/projects/{pid}/figures/fig1_overview/generate",
        json={"use_llm": False},
    )
    assert gen_fig.status_code == 200

    # 5. Configure submission metadata & verify ACM main.tex places abstract BEFORE \maketitle
    meta_resp = isolated_client.put(
        f"/api/projects/{pid}/export/metadata",
        json={
            "title": "Overleaf Ready Research Pipeline",
            "authors": [
                {
                    "name": "Alice Zhang",
                    "affiliation": "Test University",
                    "email": "alice@test.edu",
                    "orcid": "",
                }
            ],
            "keywords": ["agentic workflows", "LaTeX"],
            "acm_ccs_concept": "Computing methodologies~Natural language generation",
            "acknowledgments": "Supported by open science.",
            "anonymous_submission": False,
            "include_review_changelog": True,
        },
    )
    assert meta_resp.status_code == 200
    preview = meta_resp.json()["main_tex_preview"]
    assert preview.index(r"\begin{abstract}") < preview.index(r"\maketitle")
    assert r"\ccsdesc" in preview

    # 6. Build Overleaf ZIP package and inspect contents
    build_resp = isolated_client.post(
        f"/api/projects/{pid}/export/build",
        json={"run_compiler_check": False},
    )
    assert build_resp.status_code == 200
    build = build_resp.json()
    assert build["preflight_passed"] is True
    assert build["figure_pdf_count"] >= 1
    assert "main.tex" in build["files_in_zip"]
    assert "references.bib" in build["files_in_zip"]
    assert "acmart.cls" in build["files_in_zip"]
    assert "ACM-Reference-Format.bst" in build["files_in_zip"]
    assert "figures/fig1_overview.pdf" in build["files_in_zip"]
    assert "sections/03_methodology.tex" in build["files_in_zip"]

    # Download ZIP via HTTP & inspect auto-injected figure environment inside section .tex
    dl = isolated_client.get(f"/api/projects/{pid}/export/download/{build['zip_filename']}")
    assert dl.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        sec3_tex = zf.read("sections/03_methodology.tex").decode("utf-8")
        assert r"\includegraphics[width=\textwidth]{figures/fig1_overview.pdf}" in sec3_tex
        assert zf.read("figures/fig1_overview.pdf")[:5] == b"%PDF-"

    # 7. Switch preset to IEEE -> verify \maketitle appears BEFORE \begin{abstract} + IEEEkeywords
    isolated_client.post(
        f"/api/projects/{pid}/writing/template/preset",
        json={"preset_id": "ieee_conference"},
    )
    ieee_ws = isolated_client.get(f"/api/projects/{pid}/export").json()
    ieee_tex = ieee_ws["main_tex_preview"]
    assert ieee_tex.index(r"\maketitle") < ieee_tex.index(r"\begin{abstract}")
    assert r"\begin{IEEEkeywords}" in ieee_tex


def test_optional_studio_access_token_auth_middleware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    monkeypatch.setenv("STUDIO_ACCESS_TOKEN", "top-secret-web-token")

    with TestClient(app) as client:
        # /api/health stays accessible for container healthchecks
        assert client.get("/api/health").status_code == 200
        # Protected route rejects missing or wrong token
        assert client.get("/api/projects").status_code == 401
        assert client.get("/api/projects", headers={"X-Studio-Token": "wrong"}).status_code == 401
        # Valid header or query token succeeds
        assert (
            client.get(
                "/api/projects", headers={"X-Studio-Token": "top-secret-web-token"}
            ).status_code
            == 200
        )
        assert client.get("/api/projects?token=top-secret-web-token").status_code == 200


def test_latex_studio_file_ops_sync_diagnostics_and_pack_zip(
    isolated_client: TestClient,
) -> None:
    from app.services.export.studio import parse_latex_diagnostics

    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Smart Health Perspective",
            "topic": "mental health, digital phenotyping",
            "venue_template": "Elsevier Journal (elsarticle — Smart Health)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]

    # Upload multi-file Elsevier ZIP
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("elsarticle.cls", "% elsarticle class\n")
        zf.writestr(
            "elsarticle-template-harv.tex",
            "\\documentclass[preprint,12pt]{elsarticle}\n"
            "\\journal{Smart Health}\n"
            "\\begin{document}\n"
            "\\begin{frontmatter}\\title{Smart Health Perspective}\\end{frontmatter}\n"
            "\\input{sections/intro}\n"
            "\\end{document}\n",
        )
        zf.writestr("sections/intro.tex", "\\section{Introduction}\nInitial draft.\n")

    up = isolated_client.post(
        f"/api/projects/{pid}/writing/template/upload",
        files={"file": ("smarthealth.zip", buf.getvalue(), "application/zip")},
    )
    assert up.status_code == 200

    # Opening LaTeX Studio auto-initializes from uploaded template ZIP when no pipeline draft exists
    st = isolated_client.get(f"/api/projects/{pid}/export/studio")
    assert st.status_code == 200
    body = st.json()
    assert body["entry_file"] == "elsarticle-template-harv.tex"
    assert body["has_template_zip"] is True
    paths = [f["path"] for f in body["files"]]
    assert "elsarticle-template-harv.tex" in paths
    assert "sections/intro.tex" in paths

    # Read, edit, create, and delete files safely
    rd = isolated_client.get(
        f"/api/projects/{pid}/export/studio/file", params={"path": "sections/intro.tex"}
    )
    assert rd.status_code == 200
    assert "Initial draft." in rd.json()["content"]

    wr = isolated_client.put(
        f"/api/projects/{pid}/export/studio/file",
        json={"path": "sections/deployment.tex", "content": "\\section{Deployment}\nEdge-cloud.\n"},
    )
    assert wr.status_code == 200
    assert wr.json()["path"] == "sections/deployment.tex"

    # Path traversal must be rejected
    bad = isolated_client.put(
        f"/api/projects/{pid}/export/studio/file",
        json={"path": "../../evil.tex", "content": "nope"},
    )
    assert bad.status_code == 400

    # Pack live studio files into Overleaf ZIP
    packed = isolated_client.post(f"/api/projects/{pid}/export/studio/pack-zip")
    assert packed.status_code == 200
    rec = packed.json()
    assert "sections/deployment.tex" in rec["files_in_zip"]
    assert "elsarticle-template-harv.tex" in rec["files_in_zip"]

    # Delete created file
    dl_file = isolated_client.delete(
        f"/api/projects/{pid}/export/studio/file", params={"path": "sections/deployment.tex"}
    )
    assert dl_file.status_code == 200
    assert all(f["path"] != "sections/deployment.tex" for f in dl_file.json()["files"])

    # Sync from pipeline mode switches entry to main.tex
    synced = isolated_client.post(
        f"/api/projects/{pid}/export/studio/sync", json={"mode": "pipeline"}
    )
    assert synced.status_code == 200
    assert synced.json()["entry_file"] == "main.tex"

    # Verify diagnostic parser handles Tectonic + TeX classic errors & warnings
    sample_log = (
        "error: sections/intro.tex:14: Undefined control sequence.\n"
        "! Missing $ inserted.\n"
        "l.27 x_1 = 2\n"
        "LaTeX Warning: Citation `doe2025' on page 1 undefined on input line 9.\n"
    )
    diags = parse_latex_diagnostics(sample_log, "main.tex")
    assert any(d.severity == "error" and d.file == "sections/intro.tex" and d.line == 14 for d in diags)
    assert any(d.severity == "error" and d.line == 27 for d in diags)
    assert any(d.severity == "warning" and d.line == 9 for d in diags)
