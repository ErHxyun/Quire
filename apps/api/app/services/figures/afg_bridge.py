from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import get_repo_root, get_setting
from app.schemas.figures import (
    AfgCandidateReference,
    AfgStatus,
    PreferReferenceRequest,
    QueryGalleryResponse,
)

logger = logging.getLogger(__name__)

DEFAULT_STYLE_GUIDE = """# Living Scientific Figure Style Guide

_Self-evolving visual taste memory persisted across all paper projects._

## Publication Defaults (Nature / ACM / IEEE)
- **Typography**: Sans-serif (`DejaVu Sans` / `Arial`), axis labels 8–9 pt, tick labels 7–8 pt, panel letters bold 9–10 pt.
- **Fonts in PDF**: Always enforce `pdf.fonttype = 42` and `ps.fonttype = 42` (TrueType embedded, zero Type 3 bitmap fonts).
- **Palette**: Muted, colorblind-safe Okabe-Ito / Nature tones (`#1D4ED8`, `#047857`, `#D97706`, `#7C3AED`, `#DC2626`, `#475569`).
- **Layout**: Despine top and right axes (`ax.spines['top'].set_visible(False)`), subtle light dashed y-grid (`alpha=0.25`), zero overlapping text, tight bounding box (`bbox_inches='tight'`).
- **Output**: Export vector `.pdf` matching target conference column width (`single_col_width_in` or `double_col_width_in`) alongside 300 DPI `.png` preview.

## Liked Aesthetic Signals
- _(Click Like on candidate figures in W6 to evolve your preferences here.)_

## Enforced Anti-Patterns (Avoid)
- Cluttered 3D effects, neon rainbow colormaps (`jet`), overlapping tick labels, occluded legends, and uncropped A4 margins.
"""

FALLBACK_STARTER_REFS: list[dict[str, Any]] = [
    {
        "stable_candidate_id": "BAR-NATURE-01",
        "plot_type": "bar_chart",
        "source_repo": "starter/nature-clean-bars",
        "quality_score": 82.0,
        "why_suggested": "Clean grouped bar comparison with error bars, subtle dashed y-grid, and Okabe-Ito palette.",
        "tags": ["bar_chart", "benchmark_performance", "clean_palette", "error_bars"],
    },
    {
        "stable_candidate_id": "LINE-SCALING-02",
        "plot_type": "line_chart",
        "source_repo": "starter/scaling-curves",
        "quality_score": 85.0,
        "why_suggested": "Multi-curve scaling plot with shaded confidence bands and direct end-of-line labels.",
        "tags": ["line_chart", "benchmark_performance", "confidence_band", "direct_labels"],
    },
    {
        "stable_candidate_id": "HEAT-MATRIX-03",
        "plot_type": "heatmap_matrix",
        "source_repo": "starter/annotated-heatmap",
        "quality_score": 80.0,
        "why_suggested": "Perceptually uniform viridis/cividis heatmap matrix with crisp cell annotations.",
        "tags": ["heatmap_matrix", "ablation", "perceptual_cmap", "clean_layout"],
    },
    {
        "stable_candidate_id": "MULTI-PANEL-04",
        "plot_type": "multi_panel_figure",
        "source_repo": "starter/nature-2col-plate",
        "quality_score": 88.0,
        "why_suggested": "Double-column asymmetric multi-panel figure with bold (a)/(b)/(c) panel headers.",
        "tags": ["multi_panel_figure", "double_column", "architecture", "publication_grade"],
    },
]


def get_afg_root() -> Path:
    raw = Path(get_setting("AGENT_FIGURE_GALLERY_ROOT") or "vendor/AgentFigureGallery")
    if raw.is_absolute():
        return raw
    return (get_repo_root() / raw).resolve()


def get_afg_profile_dir() -> Path:
    raw = Path(get_setting("AFG_PROFILE_DIR") or "data/afg_profile")
    path = raw if raw.is_absolute() else (get_repo_root() / raw).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _prefs_file(profile_dir: Path) -> Path:
    return profile_dir / "preferences.json"


def _style_guide_file(profile_dir: Path) -> Path:
    return profile_dir / "LIVING_STYLE_GUIDE.md"


def load_preferences(profile_dir: Path) -> dict[str, Any]:
    pf = _prefs_file(profile_dir)
    if not pf.is_file():
        return {"likes": {}, "rejects": {}, "tag_weights": {}}
    try:
        return json.loads(pf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"likes": {}, "rejects": {}, "tag_weights": {}}


def save_preferences(profile_dir: Path, prefs: dict[str, Any]) -> None:
    profile_dir.mkdir(parents=True, exist_ok=True)
    _prefs_file(profile_dir).write_text(json.dumps(prefs, indent=2), encoding="utf-8")


def load_style_guide(profile_dir: Path) -> str:
    sg = _style_guide_file(profile_dir)
    if not sg.is_file():
        sg.write_text(DEFAULT_STYLE_GUIDE, encoding="utf-8")
    return sg.read_text(encoding="utf-8")


def save_style_guide(profile_dir: Path, markdown: str) -> str:
    sg = _style_guide_file(profile_dir)
    cleaned = markdown.replace("\r\n", "\n").strip() + "\n"
    sg.write_text(cleaned, encoding="utf-8")
    return cleaned


def _load_afg_index(afg_root: Path) -> list[dict[str, Any]]:
    idx_file = afg_root / "data" / "reference_candidate_index.json"
    if not idx_file.is_file():
        return []
    try:
        data = json.loads(idx_file.read_text(encoding="utf-8"))
        cands = data.get("candidates")
        return cands if isinstance(cands, list) else []
    except (OSError, ValueError) as exc:
        logger.warning("Failed to parse AgentFigureGallery index %s: %s", idx_file, exc)
        return []


def get_afg_status() -> AfgStatus:
    afg_root = get_afg_root()
    profile_dir = get_afg_profile_dir()
    prefs = load_preferences(profile_dir)
    style_md = load_style_guide(profile_dir)

    candidates = _load_afg_index(afg_root)
    cli_available = (afg_root / "agentfiguregallery" / "cli.py").is_file()
    mounted = afg_root.is_dir() and (len(candidates) > 0 or cli_available)

    note = (
        f"Mounted ErHxyun/AgentFigureGallery ({len(candidates)} curated previews + CLI ready)."
        if mounted
        else "AgentFigureGallery repo not mounted yet — using starter presets. Run `git submodule update --init` or configure path in Settings."
    )

    return AfgStatus(
        mounted=mounted,
        repo_root=str(afg_root),
        profile_dir=str(profile_dir),
        cli_available=cli_available,
        reference_count=len(candidates) if candidates else len(FALLBACK_STARTER_REFS),
        style_guide_md=style_md,
        liked_count=len(prefs.get("likes") or {}),
        rejected_count=len(prefs.get("rejects") or {}),
        note=note,
    )


def query_gallery_references(
    task: str,
    plot_type: str = "",
    limit: int = 12,
) -> QueryGalleryResponse:
    """Rank AgentFigureGallery references by task overlap, plot type, quality, and personal taste weights."""
    afg_root = get_afg_root()
    profile_dir = get_afg_profile_dir()
    prefs = load_preferences(profile_dir)
    likes: dict[str, Any] = prefs.get("likes") or {}
    rejects: dict[str, Any] = prefs.get("rejects") or {}
    tag_weights: dict[str, float] = prefs.get("tag_weights") or {}

    raw_items = _load_afg_index(afg_root)
    engine = "afg_local_index"
    if not raw_items:
        raw_items = FALLBACK_STARTER_REFS
        engine = "starter_fallback"

    task_tokens = set(re.findall(r"[a-z0-9]{2,}", task.lower()))
    pt_filter = plot_type.strip().lower()

    scored: list[tuple[float, AfgCandidateReference]] = []
    for item in raw_items:
        ref_id = str(item.get("stable_candidate_id") or item.get("candidate_id") or "").strip()
        if not ref_id:
            continue
        item_pt = str(item.get("plot_type") or item.get("primary_plot_type") or "").strip()
        if pt_filter and pt_filter != "all" and pt_filter not in item_pt.lower():
            continue

        tags = [str(t) for t in (item.get("tags") or [])]
        why = str(item.get("why_suggested") or "")
        repo = str(item.get("source_repo") or item.get("repo") or "")
        base_q = float(item.get("quality_score") or 50.0)

        haystack = set(
            re.findall(r"[a-z0-9]{2,}", f"{item_pt} {' '.join(tags)} {why} {repo}".lower())
        )
        overlap = len(task_tokens & haystack)

        taste_boost = sum(float(tag_weights.get(t, 0.0)) for t in tags) * 5.0
        if ref_id in likes:
            taste_boost += 20.0
        if ref_id in rejects:
            taste_boost -= 45.0

        total_score = round(base_q + overlap * 8.0 + taste_boost, 2)
        preview_rel = item.get("preview_path_rel") or item.get("preview_path")
        if preview_rel and not (afg_root / str(preview_rel)).is_file():
            preview_rel = None

        scored.append(
            (
                total_score,
                AfgCandidateReference(
                    ref_id=ref_id,
                    title=why or f"{item_pt} ({repo})",
                    plot_type=item_pt,
                    source=repo,
                    score=total_score,
                    tags=tags[:8],
                    preview_image_rel=str(preview_rel) if preview_rel else None,
                    script_rel=str(item["script_path_rel"])
                    if item.get("script_path_rel")
                    else None,
                    liked=ref_id in likes,
                    rejected=ref_id in rejects,
                ),
            )
        )

    scored.sort(key=lambda pair: -pair[0])
    session_id = f"afg_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}"
    return QueryGalleryResponse(
        session_id=session_id,
        engine=engine,
        candidates=[c for _, c in scored[:limit]],
    )


def _distill_style_guide(profile_dir: Path, prefs: dict[str, Any]) -> str:
    """Evolve LIVING_STYLE_GUIDE.md from accumulated likes, rejections, tags, and notes."""
    existing = load_style_guide(profile_dir)
    likes: dict[str, Any] = prefs.get("likes") or {}
    rejects: dict[str, Any] = prefs.get("rejects") or {}
    tag_weights: dict[str, float] = prefs.get("tag_weights") or {}

    positive_tags = [t for t, w in sorted(tag_weights.items(), key=lambda kv: -kv[1]) if w > 0][:10]
    negative_tags = [t for t, w in sorted(tag_weights.items(), key=lambda kv: kv[1]) if w < 0][:10]
    reject_notes = [
        str(v.get("note")).strip()
        for v in rejects.values()
        if isinstance(v, dict) and str(v.get("note") or "").strip()
    ][:8]

    marker = "## Evolved Taste Memory (Auto-Distilled)"
    base = existing.split(marker, 1)[0].rstrip()
    lines = [
        base,
        "",
        marker,
        (
            f"_Last evolved: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} "
            f"({len(likes)} liked, {len(rejects)} rejected references)._"
        ),
        "",
        f"- **Preferred Visual Tags**: {', '.join(f'`{t}`' for t in positive_tags) or 'None recorded yet'}",
        f"- **Avoided Visual Tags**: {', '.join(f'`{t}`' for t in negative_tags) or 'None recorded yet'}",
        f"- **Liked Anchor IDs**: {', '.join(f'`{k}`' for k in list(likes.keys())[:10]) or 'None'}",
    ]
    if reject_notes:
        lines.append("- **Explicit Anti-Pattern Notes**:")
        for note in reject_notes:
            lines.append(f"  - {note}")
    lines.append("")
    updated = "\n".join(lines)
    return save_style_guide(profile_dir, updated)


async def record_preference(req: PreferReferenceRequest) -> AfgStatus:
    """Record Like / Reject / Select in persistent taste memory and mirror to AFG CLI if mounted."""
    profile_dir = get_afg_profile_dir()
    prefs = load_preferences(profile_dir)
    likes: dict[str, Any] = prefs.setdefault("likes", {})
    rejects: dict[str, Any] = prefs.setdefault("rejects", {})
    tag_weights: dict[str, float] = prefs.setdefault("tag_weights", {})

    entry = {
        "tags": req.tags,
        "note": req.note.strip(),
        "updated_at": datetime.now(UTC).isoformat(),
    }

    if req.action in ("like", "select"):
        likes[req.ref_id] = entry
        rejects.pop(req.ref_id, None)
        for t in req.tags:
            tag_weights[t] = round(float(tag_weights.get(t, 0.0)) + 1.0, 2)
    elif req.action == "reject":
        rejects[req.ref_id] = entry
        likes.pop(req.ref_id, None)
        for t in req.tags:
            tag_weights[t] = round(float(tag_weights.get(t, 0.0)) - 1.5, 2)

    save_preferences(profile_dir, prefs)
    _distill_style_guide(profile_dir, prefs)

    # Best-effort mirror to mounted `agentfiguregallery evolve` CLI without blocking or crashing
    afg_root = get_afg_root()
    if (afg_root / "agentfiguregallery" / "cli.py").is_file():
        env = dict(os.environ)
        env["AGENT_FIGURE_GALLERY_ROOT"] = str(afg_root)
        env["AFG_PROFILE_DIR"] = str(profile_dir)
        env["PYTHONPATH"] = str(afg_root)
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "agentfiguregallery",
                "evolve",
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Optional AFG CLI evolve sync skipped: %s", exc)

    return get_afg_status()


def resolve_afg_preview_path(rel_path: str) -> Path | None:
    afg_root = get_afg_root().resolve()
    cleaned = rel_path.strip().lstrip("/\\")
    if ".." in Path(cleaned).parts:
        return None
    target = (afg_root / cleaned).resolve()
    if afg_root in target.parents and target.is_file():
        return target
    return None
