from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("RESEARCH_WORKFLOW_ROOT", str(tmp_path))
    monkeypatch.setenv("DATA_DIR", "data")
    monkeypatch.setenv("AFG_PROFILE_DIR", str(tmp_path / "data" / "afg_profile"))
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with TestClient(app) as client:
        yield client


def _make_sample_png_rgba(width: int = 1200, height: int = 800) -> bytes:
    """Create a realistic high-res RGBA PNG (simulating an AgentFigureGallery raster output)."""
    img = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    for x in range(100, width - 100):
        for y in range(150, height - 150):
            if (x + y) % 19 == 0:
                img.putpixel((x, y), (29, 78, 216, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_step6_figure_plotting_afg_taste_and_png_to_pdf_normalizer(
    isolated_client: TestClient,
) -> None:
    proj = isolated_client.post(
        "/api/projects",
        json={
            "title": "Publication Figure Synthesis Study",
            "topic": "scientific plotting and vector PDF normalization",
            "venue_template": "ACM sigconf (acmart)",
            "language": "en",
        },
    ).json()
    pid = proj["id"]
    ws = Path(proj["workspace_path"])

    # Select ACM preset so Stage 6 automatically inherits 3.33in single / 7.0in double widths
    isolated_client.post(
        f"/api/projects/{pid}/writing/template/preset",
        json={"preset_id": "acm_sigconf"},
    )

    # Create a figure spec & upload real CSV experiment data
    fig = isolated_client.post(
        f"/api/projects/{pid}/figures",
        json={
            "id": "fig1_benchmark",
            "title": "Main Benchmark F1 Comparison",
            "claim": "Our method outperforms strong baselines by +6.5 F1 points.",
            "plot_type": "bar_chart",
            "column_span": "single",
        },
    )
    assert fig.status_code == 201
    assert fig.json()["target_width_in"] == 3.33

    csv_bytes = (
        b"Method,F1,Precision\nBaseline A,79.2,78.1\nBaseline B,84.5,83.9\nPaperFlow,95.6,96.4\n"
    )
    csv_up = isolated_client.post(
        f"/api/projects/{pid}/figures/data/upload",
        files={"file": ("benchmark.csv", csv_bytes, "text/csv")},
    )
    assert csv_up.status_code == 200
    assert "benchmark.csv" in csv_up.json()

    isolated_client.put(
        f"/api/projects/{pid}/figures/fig1_benchmark",
        json={"data_file": "benchmark.csv"},
    )

    # Query embedded AgentFigureGallery & record Like preference -> evolves LIVING_STYLE_GUIDE.md
    q = isolated_client.post(
        f"/api/projects/{pid}/figures/gallery/query",
        json={"task": "grouped benchmark bar chart", "limit": 5},
    )
    assert q.status_code == 200
    assert len(q.json()["candidates"]) >= 1
    first_ref = q.json()["candidates"][0]

    pref = isolated_client.post(
        f"/api/projects/{pid}/figures/gallery/prefer",
        json={
            "ref_id": first_ref["ref_id"],
            "action": "like",
            "tags": ["clean_palette", "error_bars"],
            "figure_id": "fig1_benchmark",
        },
    )
    assert pref.status_code == 200
    assert pref.json()["liked_count"] == 1
    assert "clean_palette" in pref.json()["style_guide_md"]

    # 1. Generate & Execute real Matplotlib script -> True Vector PDF (zero Type 3 fonts!)
    gen = isolated_client.post(
        f"/api/projects/{pid}/figures/fig1_benchmark/generate",
        json={"use_llm": False},
    )
    assert gen.status_code == 200
    gen_data = gen.json()
    rep = gen_data["pdf_report"]
    assert rep is not None
    assert rep["source_format"] == "pdf"
    assert rep["is_vector"] is True
    assert rep["has_type3_fonts"] is False
    pdf_disk = ws / "06_figures" / "pdf" / "fig1_benchmark.pdf"
    assert pdf_disk.is_file() and pdf_disk.read_bytes()[:5] == b"%PDF-"

    # Run deterministic Visual QA -> PASSED
    qa = isolated_client.post(
        f"/api/projects/{pid}/figures/fig1_benchmark/qa",
        json={"use_llm": False},
    )
    assert qa.status_code == 200
    assert qa.json()["qa_report"]["passed"] is True
    assert qa.json()["status"] == "qa_passed"

    # 2. Test explicit PNG -> tight-cropped PDF conversion (Stage 6D Normalizer!)
    fig2 = isolated_client.post(
        f"/api/projects/{pid}/figures",
        json={
            "id": "fig2_afg_raster",
            "title": "Architecture Diagram from PNG",
            "column_span": "double",
        },
    )
    assert fig2.status_code == 201
    assert fig2.json()["target_width_in"] == 7.0

    png_bytes = _make_sample_png_rgba(2100, 1400)  # 300 DPI at 7.0in width!
    conv = isolated_client.post(
        f"/api/projects/{pid}/figures/fig2_afg_raster/upload-image",
        files={"file": ("afg_output.png", png_bytes, "image/png")},
    )
    assert conv.status_code == 200
    conv_rep = conv.json()["pdf_report"]
    assert conv_rep["source_format"] == "png"
    assert conv_rep["converted_from_raster"] is True
    assert conv_rep["width_in"] == 7.0
    assert conv_rep["effective_dpi"] == 300
    assert conv_rep["warnings"] == []

    # Verify generated tight-cropped PDF actually opens cleanly in PyMuPDF with exact width
    pdf2_path = ws / "06_figures" / "pdf" / "fig2_afg_raster.pdf"
    assert pdf2_path.is_file()
    with pymupdf.open(pdf2_path) as doc:
        assert len(doc) == 1
        assert abs(doc[0].rect.width / 72.0 - 7.0) < 0.05

    # Verify PDF & preview PNG download endpoints
    dl_pdf = isolated_client.get(f"/api/projects/{pid}/figures/fig2_afg_raster/pdf")
    assert dl_pdf.status_code == 200
    assert dl_pdf.headers["content-type"] == "application/pdf"
    dl_png = isolated_client.get(f"/api/projects/{pid}/figures/fig2_afg_raster/preview.png")
    assert dl_png.status_code == 200
    assert dl_png.headers["content-type"] == "image/png"
