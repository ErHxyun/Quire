from __future__ import annotations

import asyncio
import csv
import logging
import os
import re
import sys
from pathlib import Path

import yaml

from app.core.config import get_setting
from app.core.llm_client import LlmConfigurationError, generate_text
from app.schemas.figures import FigureSpec
from app.schemas.writing import TerminologyLock

logger = logging.getLogger(__name__)

PLOT_CODE_SYSTEM = (
    "You are an expert scientific visualization engineer writing Nature/ACM/IEEE publication-grade "
    "Python Matplotlib scripts. Output ONLY executable Python code (no prose). "
    "MANDATORY RULES:\n"
    "1. Always set `plt.rcParams['pdf.fonttype'] = 42` and `plt.rcParams['ps.fonttype'] = 42`.\n"
    "2. Read environment variables `OUTPUT_PDF_PATH`, `OUTPUT_PNG_PATH`, `TARGET_WIDTH_IN`, and optional `DATA_CSV_PATH`.\n"
    "3. Save BOTH vector PDF (`bbox_inches='tight'`) to `OUTPUT_PDF_PATH` AND 300 DPI PNG to `OUTPUT_PNG_PATH`.\n"
    "4. Despine top and right spines, use muted colorblind-safe Okabe-Ito colors, legible 7-9pt labels, zero overlapping text."
)


def _summarize_csv(csv_path: Path | None) -> str:
    if not csv_path or not csv_path.is_file():
        return "(No CSV uploaded — use clean illustrative placeholder metrics clearly marked.)"
    lines: list[str] = []
    with csv_path.open("r", encoding="utf-8", errors="replace", newline="") as fp:
        reader = csv.reader(fp)
        for i, row in enumerate(reader):
            lines.append(", ".join(row))
            if i >= 10:
                break
    return "\n".join(lines)


def _extract_python_code(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:python|py)?\s*\n([\s\S]*?)\n```", text)
    if fence:
        return fence.group(1).strip() + "\n"
    return text + "\n"


def build_deterministic_plot_script(
    spec: FigureSpec,
    data_csv_path: Path | None,
) -> str:
    """Clean, publication-grade Nature/ACM Matplotlib template that works immediately on real CSV or defaults."""
    safe_title = spec.title.replace('"', '\\"')
    safe_claim = (spec.claim or "Metric").replace('"', '\\"')
    plot_kind = spec.plot_type.lower()

    return f'''"""Auto-generated reproducible publication plot script for {spec.id}."""
import csv
import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# Enforce TrueType font embedding (IEEE PDF eXpress & ACM TAPS compliant — zero Type 3 fonts)
plt.rcParams["pdf.fonttype"] = 42
plt.rcParams["ps.fonttype"] = 42
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial"]
plt.rcParams["axes.spines.top"] = False
plt.rcParams["axes.spines.right"] = False

OUT_PDF = Path(os.environ["OUTPUT_PDF_PATH"])
OUT_PNG = Path(os.environ["OUTPUT_PNG_PATH"])
WIDTH_IN = float(os.environ.get("TARGET_WIDTH_IN", "{spec.target_width_in}"))
DATA_CSV = os.environ.get("DATA_CSV_PATH", "")

PALETTE = ["#1D4ED8", "#047857", "#D97706", "#7C3AED", "#DC2626", "#475569"]

labels = ["Baseline A", "Baseline B", "Ablation", "Proposed"]
series = {{"Score (%)": [78.4, 83.2, 89.1, 95.6]}}
x_label = "Method"
y_label = "Score (%)"

if DATA_CSV and Path(DATA_CSV).is_file():
    with open(DATA_CSV, "r", encoding="utf-8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    if rows:
        cols = list(rows[0].keys())
        x_col = cols[0]
        x_label = x_col
        labels = [str(r[x_col]) for r in rows]
        parsed_series = {{}}
        for col in cols[1:]:
            vals = []
            ok = True
            for r in rows:
                try:
                    vals.append(float(r[col]))
                except (TypeError, ValueError):
                    ok = False
                    break
            if ok and vals:
                parsed_series[col] = vals
        if parsed_series:
            series = parsed_series
            y_label = cols[1] if len(parsed_series) == 1 else "Value"

height_in = max(2.2, round(WIDTH_IN * 0.62, 2))
fig, ax = plt.subplots(figsize=(WIDTH_IN, height_in), constrained_layout=True)

plot_kind = "{plot_kind}"
x = np.arange(len(labels))
series_names = list(series.keys())

if "line" in plot_kind:
    for idx, name in enumerate(series_names):
        ax.plot(
            x,
            series[name],
            marker="o",
            linewidth=1.8,
            markersize=4.5,
            color=PALETTE[idx % len(PALETTE)],
            label=name,
        )
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7.5)
elif "heat" in plot_kind or "matrix" in plot_kind:
    mat = np.array([series[n] for n in series_names], dtype=float)
    im = ax.imshow(mat, cmap="viridis", aspect="auto")
    ax.set_xticks(np.arange(len(labels)))
    ax.set_xticklabels(labels, fontsize=7.5)
    ax.set_yticks(np.arange(len(series_names)))
    ax.set_yticklabels(series_names, fontsize=7.5)
    fig.colorbar(im, ax=ax, shrink=0.85)
else:
    n_s = len(series_names)
    bar_w = min(0.68 / max(n_s, 1), 0.38)
    for idx, name in enumerate(series_names):
        offset = (idx - (n_s - 1) / 2.0) * bar_w
        bars = ax.bar(
            x + offset,
            series[name],
            width=bar_w * 0.92,
            color=PALETTE[idx % len(PALETTE)],
            edgecolor="white",
            linewidth=0.6,
            label=name,
        )
        if n_s <= 2 and len(labels) <= 8:
            for bar in bars:
                h = bar.get_height()
                ax.annotate(
                    f"{{h:.1f}}",
                    xy=(bar.get_x() + bar.get_width() / 2.0, h),
                    xytext=(0, 2.5),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=6.5,
                    color="#18181B",
                )
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=7.5)

ax.set_title("{safe_title}", fontsize=9, fontweight="semibold", pad=8)
ax.set_xlabel(x_label, fontsize=8)
ax.set_ylabel(y_label, fontsize=8)
ax.tick_params(axis="both", labelsize=7.5)
ax.yaxis.grid(True, linestyle="--", alpha=0.25, color="#94A3B8")
ax.set_axisbelow(True)
if len(series_names) > 1:
    ax.legend(frameon=False, fontsize=7, loc="best")

OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
OUT_PNG.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT_PDF, format="pdf", bbox_inches="tight", dpi=300)
fig.savefig(OUT_PNG, format="png", bbox_inches="tight", dpi=300)
plt.close(fig)
print(f"Saved vector PDF -> {{OUT_PDF}} ({{WIDTH_IN}}in) — {safe_claim[:60]}")
'''


async def generate_plot_script(
    spec: FigureSpec,
    data_csv_path: Path | None,
    style_guide_md: str,
    terminology_lock: TerminologyLock,
    extra_instructions: str = "",
    use_llm: bool = True,
) -> tuple[str, str]:
    """Generate a reproducible Matplotlib script honoring LIVING_STYLE_GUIDE & locked terms."""
    if use_llm:
        writer_spec = f"gemini:{get_setting('WRITER_MODEL') or 'gemini-neon'}"
        term_yaml = yaml.safe_dump(
            terminology_lock.model_dump(), sort_keys=False, allow_unicode=True
        )
        csv_preview = _summarize_csv(data_csv_path)
        prompt = f"""Write a self-contained, executable Python Matplotlib script for figure `{spec.id}`.

## Figure Specification
- Title: {spec.title}
- Scientific Claim: {spec.claim}
- Plot Type: {spec.plot_type}
- Target Column Span: {spec.column_span}-column (exact width = {spec.target_width_in} inches)
- Selected AgentFigureGallery Reference IDs: {spec.selected_ref_ids}
- Extra Instructions: {extra_instructions or "None"}

## Personal Living Style Guide (MUST FOLLOW)
{style_guide_md[:2500]}

## Locked Terminology (Axis/Legend Labels MUST Match)
```yaml
{term_yaml}
```

## CSV Data Preview (read dynamically from `os.environ.get("DATA_CSV_PATH", "")`)
```csv
{csv_preview}
```

Remember: set `matplotlib.use("Agg")`, `pdf.fonttype = 42`, save vector PDF to `os.environ["OUTPUT_PDF_PATH"]` and 300 DPI PNG to `os.environ["OUTPUT_PNG_PATH"]`. Output ONLY Python code.
"""
        try:
            raw, label = await generate_text(
                prompt=prompt,
                system_prompt=PLOT_CODE_SYSTEM,
                model_spec=writer_spec,
                temperature=0.2,
                max_tokens=2600,
            )
            code = _extract_python_code(raw)
            if "matplotlib" in code and "savefig" in code:
                return code, f"llm:{label}"
        except (LlmConfigurationError, Exception) as exc:  # noqa: BLE001
            logger.info("Falling back to deterministic Matplotlib script for %s: %s", spec.id, exc)

    return build_deterministic_plot_script(spec, data_csv_path), "deterministic_matplotlib"


async def execute_plot_script(
    script_path: Path,
    output_pdf_path: Path,
    output_png_path: Path,
    target_width_in: float,
    data_csv_path: Path | None = None,
    timeout: float = 35.0,
) -> tuple[Path, str]:
    """Execute plotting script in isolated subprocess and return primary generated figure path."""
    env = dict(os.environ)
    env["MPLBACKEND"] = "Agg"
    env["OUTPUT_PDF_PATH"] = str(output_pdf_path)
    env["OUTPUT_PNG_PATH"] = str(output_png_path)
    env["TARGET_WIDTH_IN"] = str(target_width_in)
    env["DATA_CSV_PATH"] = str(data_csv_path) if data_csv_path and data_csv_path.is_file() else ""

    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script_path),
        cwd=str(script_path.parent),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError as exc:
        proc.kill()
        raise RuntimeError(f"Plotting script timed out after {timeout}s.") from exc

    stdout = out_b.decode("utf-8", errors="replace").strip()
    stderr = err_b.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        raise RuntimeError(f"Plot script failed (exit {proc.returncode}): {stderr or stdout}")

    # Prefer vector PDF output if created; else fall back to PNG (which Stage 6D converts to PDF!)
    if output_pdf_path.is_file():
        return output_pdf_path, stdout
    if output_png_path.is_file():
        return output_png_path, stdout
    raise RuntimeError("Plot script exited 0 but did not write OUTPUT_PDF_PATH or OUTPUT_PNG_PATH.")
