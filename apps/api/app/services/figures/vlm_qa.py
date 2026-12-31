from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pymupdf
import yaml

from app.core.config import get_setting
from app.core.llm_client import (
    LlmConfigurationError,
    extract_json_object,
    generate_with_image,
)
from app.schemas.figures import FigureSpec, PdfNormalizationReport, VlmQaReport
from app.schemas.writing import TerminologyLock

logger = logging.getLogger(__name__)

VLM_QA_SYSTEM = (
    "You are a Nature/ACM/IEEE publication figure visual quality inspector. "
    "Critically examine the rendered figure image for readability at journal column width, "
    "text/label overlaps, legend occlusion, colorblind accessibility, and terminology accuracy. "
    "Output STRICT JSON only."
)


def _deterministic_visual_checks(
    preview_png: Path,
    pdf_report: PdfNormalizationReport,
) -> tuple[dict[str, bool], list[str]]:
    checks: dict[str, bool] = {
        "pdf_exists": True,
        "no_type3_fonts": not pdf_report.has_type3_fonts,
        "resolution_ok": (pdf_report.effective_dpi is None) or (pdf_report.effective_dpi >= 250),
        "non_blank_render": True,
        "aspect_ratio_sane": True,
    }
    issues: list[str] = list(pdf_report.warnings)

    if preview_png.is_file():
        pix = pymupdf.Pixmap(str(preview_png))
        arr = np.frombuffer(pix.samples, dtype=np.uint8)
        # Check pixel variance to catch empty white renders
        if float(np.std(arr)) < 2.0:
            checks["non_blank_render"] = False
            issues.append("Rendered image appears nearly blank (low pixel variance).")

    if pdf_report.width_in > 0 and pdf_report.height_in > 0:
        ratio = pdf_report.height_in / pdf_report.width_in
        if ratio < 0.25 or ratio > 2.4:
            checks["aspect_ratio_sane"] = False
            issues.append(
                f"Extreme aspect ratio ({pdf_report.width_in}in × {pdf_report.height_in}in) — check layout."
            )

    return checks, issues


async def run_vlm_visual_qa(
    spec: FigureSpec,
    preview_png: Path,
    pdf_report: PdfNormalizationReport,
    terminology_lock: TerminologyLock,
    style_guide_md: str,
    use_llm: bool = True,
) -> VlmQaReport:
    """Combine deterministic PDF/pixel checks with multimodal VLM visual inspection."""
    checks, issues = _deterministic_visual_checks(preview_png, pdf_report)
    model_used = "deterministic_inspector"
    score = 9.0 if all(checks.values()) else 6.0
    suggested_fix = ""

    if use_llm and preview_png.is_file():
        vlm_spec = (
            get_setting("VLM_QA_MODEL") or f"gemini:{get_setting('WRITER_MODEL') or 'gemini-neon'}"
        )
        term_yaml = yaml.safe_dump(
            terminology_lock.model_dump(), sort_keys=False, allow_unicode=True
        )
        prompt = f"""Inspect this rendered scientific figure `{spec.id}` intended for a {spec.column_span}-column layout ({spec.target_width_in} inches wide).

Title: {spec.title}
Claim: {spec.claim}
Locked Terminology:
```yaml
{term_yaml}
```
Style Guide Excerpt:
{style_guide_md[:1200]}

Return STRICT JSON:
{{
  "passed": true,
  "score": 8.8,
  "checks": {{
    "no_text_overlap": true,
    "readable_at_column_width": true,
    "colorblind_safe": true,
    "terminology_aligned": true,
    "legend_clean": true
  }},
  "issues": ["List any visual defects; empty if clean"],
  "suggested_code_fix": "Concise matplotlib code fix if defects exist, else empty string"
}}
"""
        try:
            raw, label = await generate_with_image(
                prompt=prompt,
                image_bytes=preview_png.read_bytes(),
                mime_type="image/png",
                system_prompt=VLM_QA_SYSTEM,
                model_spec=vlm_spec,
            )
            data = extract_json_object(raw)
            model_used = f"vlm:{label}"
            vlm_checks = data.get("checks") or {}
            if isinstance(vlm_checks, dict):
                for k, v in vlm_checks.items():
                    checks[str(k)] = bool(v)
            vlm_issues = [str(x).strip() for x in (data.get("issues") or []) if str(x).strip()]
            issues.extend(vlm_issues)
            score = float(data.get("score") or score)
            suggested_fix = str(data.get("suggested_code_fix") or "").strip()
            passed = bool(data.get("passed", True)) and all(checks.values()) and not vlm_issues
            return VlmQaReport(
                passed=passed,
                model_used=model_used,
                score=round(max(1.0, min(10.0, score)), 1),
                checks=checks,
                issues=issues,
                suggested_code_fix=suggested_fix,
                checked_at=datetime.now(UTC),
            )
        except (LlmConfigurationError, Exception) as exc:  # noqa: BLE001
            logger.info("VLM QA falling back to deterministic inspector: %s", exc)

    passed = all(checks.values()) and not any("blank" in i.lower() for i in issues)
    return VlmQaReport(
        passed=passed,
        model_used=model_used,
        score=score,
        checks=checks,
        issues=issues,
        suggested_code_fix=suggested_fix,
        checked_at=datetime.now(UTC),
    )
