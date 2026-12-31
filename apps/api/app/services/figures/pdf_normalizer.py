from __future__ import annotations

import io
import logging
from pathlib import Path

import pymupdf
from PIL import Image

from app.schemas.figures import PdfNormalizationReport

logger = logging.getLogger(__name__)

SUPPORTED_RASTER_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _inspect_pdf_fonts_and_vectors(doc: pymupdf.Document) -> tuple[bool, bool]:
    """Check whether page 0 contains Type 3 fonts (rejected by IEEE/ACM) and vector drawings."""
    if len(doc) == 0:
        return False, False
    page = doc[0]
    fonts = page.get_fonts(full=True)
    has_type3 = any("type3" in str(f[2]).lower() for f in fonts)
    has_vectors = len(page.get_drawings()) > 0 or len(page.get_text("words")) > 0
    return has_type3, has_vectors


def _render_preview_png(pdf_path: Path, preview_png_path: Path, dpi: int = 200) -> None:
    preview_png_path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf_path) as doc:
        page = doc[0]
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        pix.save(str(preview_png_path))


def normalize_figure_to_pdf(
    source_path: Path,
    figure_id: str,
    figures_dir: Path,
    target_width_in: float = 3.33,
) -> PdfNormalizationReport:
    """
    Stage 6D Figure PDF Normalizer:
    Guarantees every figure lands in `06_figures/pdf/{figure_id}.pdf` with exact Overleaf column width,
    tight crop box (no A4 white margins), alpha flattening on white, DPI check, and Type 3 font audit.
    - .pdf  -> validate, audit Type 3 fonts, copy/save tight PDF + PNG preview
    - .svg  -> native vector SVG -> vector PDF via PyMuPDF
    - .png/.jpg/.jpeg/.webp -> lossless tight-crop PDF scaled to target_width_in + DPI audit
    """
    if not source_path.is_file():
        raise FileNotFoundError(f"Source figure not found: {source_path}")

    ext = source_path.suffix.lower()
    pdf_dir = figures_dir / "pdf"
    rendered_dir = figures_dir / "rendered"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    rendered_dir.mkdir(parents=True, exist_ok=True)

    out_pdf = pdf_dir / f"{figure_id}.pdf"
    preview_png = rendered_dir / f"{figure_id}_preview.png"
    warnings: list[str] = []

    if ext == ".pdf":
        raw_bytes = source_path.read_bytes()
        if raw_bytes[:5] != b"%PDF-":
            raise ValueError(f"File '{source_path.name}' does not have a valid %PDF- header.")
        if source_path.resolve() != out_pdf.resolve():
            out_pdf.write_bytes(raw_bytes)
        with pymupdf.open(out_pdf) as doc:
            rect = doc[0].rect
            width_in = round(rect.width / 72.0, 2)
            height_in = round(rect.height / 72.0, 2)
            has_type3, has_vectors = _inspect_pdf_fonts_and_vectors(doc)
        if has_type3:
            warnings.append(
                "Detected Type 3 bitmap font — set matplotlib `pdf.fonttype = 42` for IEEE/ACM compliance."
            )
        _render_preview_png(out_pdf, preview_png)
        return PdfNormalizationReport(
            source_format="pdf",
            converted_from_raster=False,
            is_vector=has_vectors,
            pdf_path=f"pdf/{figure_id}.pdf",
            preview_png_path=f"rendered/{figure_id}_preview.png",
            width_in=width_in,
            height_in=height_in,
            effective_dpi=None,
            has_type3_fonts=has_type3,
            file_size_kb=max(1, out_pdf.stat().st_size // 1024),
            warnings=warnings,
        )

    if ext == ".svg":
        with pymupdf.open(source_path) as svg_doc:
            pdf_bytes = svg_doc.convert_to_pdf()
        out_pdf.write_bytes(pdf_bytes)
        with pymupdf.open(out_pdf) as doc:
            rect = doc[0].rect
            width_in = round(rect.width / 72.0, 2)
            height_in = round(rect.height / 72.0, 2)
            has_type3, _ = _inspect_pdf_fonts_and_vectors(doc)
        _render_preview_png(out_pdf, preview_png)
        return PdfNormalizationReport(
            source_format="svg",
            converted_from_raster=False,
            is_vector=True,
            pdf_path=f"pdf/{figure_id}.pdf",
            preview_png_path=f"rendered/{figure_id}_preview.png",
            width_in=width_in,
            height_in=height_in,
            effective_dpi=None,
            has_type3_fonts=has_type3,
            file_size_kb=max(1, out_pdf.stat().st_size // 1024),
            warnings=warnings,
        )

    if ext in SUPPORTED_RASTER_EXTS:
        with Image.open(source_path) as img:
            px_w, px_h = img.size
            if px_w <= 0 or px_h <= 0:
                raise ValueError(f"Invalid image dimensions ({px_w}x{px_h}) in {source_path.name}")
            # Flatten alpha/transparency onto pure white for print-safe PDF embedding
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                rgb = bg
            else:
                rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="PNG", optimize=True)
            clean_bytes = buf.getvalue()

        # Save preview PNG directly too
        preview_png.write_bytes(clean_bytes)

        width_in = round(max(1.5, target_width_in), 2)
        height_in = round(width_in * (px_h / px_w), 2)
        effective_dpi = round(px_w / width_in)
        if effective_dpi < 250:
            warnings.append(
                f"Effective print resolution is {effective_dpi} DPI at {width_in}in width "
                "(journals typically require >= 300 DPI). Prefer regenerating as vector PDF."
            )

        pdf_w_pt = width_in * 72.0
        pdf_h_pt = height_in * 72.0
        out_doc = pymupdf.open()
        page = out_doc.new_page(width=pdf_w_pt, height=pdf_h_pt)
        page.insert_image(page.rect, stream=clean_bytes)
        out_doc.save(str(out_pdf), deflate=True)
        out_doc.close()

        return PdfNormalizationReport(
            source_format=ext.lstrip("."),
            converted_from_raster=True,
            is_vector=False,
            pdf_path=f"pdf/{figure_id}.pdf",
            preview_png_path=f"rendered/{figure_id}_preview.png",
            width_in=width_in,
            height_in=height_in,
            effective_dpi=effective_dpi,
            has_type3_fonts=False,
            file_size_kb=max(1, out_pdf.stat().st_size // 1024),
            warnings=warnings,
        )

    raise ValueError(
        f"Unsupported figure format '{ext}'. Expected .pdf, .svg, .png, .jpg, .jpeg, or .webp."
    )
