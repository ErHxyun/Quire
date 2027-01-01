from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import HTTPException

from app.core.events import event_bus
from app.core.workspace import load_project, update_stage_status
from app.schemas.export import (
    ExportBuildRecord,
    LatexCompileRequest,
    LatexCompileResponse,
    LatexDiagnostic,
    LatexStudioResponse,
    StudioFileContent,
    StudioFileItem,
    StudioFileWriteRequest,
    StudioSyncRequest,
)
from app.schemas.models import StageId, StageStatus
from app.services.export.packager import (
    detect_latex_compiler,
    render_overleaf_main_tex,
    render_section_with_figures,
)
from app.services.export.service import _load_builds, _save_builds, load_export_metadata
from app.services.figures.service import load_figure_specs
from app.services.literature.service import read_bibtex_text
from app.services.writing.service import load_outline, load_template_profile

logger = logging.getLogger(__name__)

EDITABLE_EXTS = {".tex", ".bib", ".cls", ".bst", ".sty", ".txt", ".md", ".yaml", ".yml", ".cfg"}
AUX_EXTS = {
    ".aux",
    ".log",
    ".out",
    ".bbl",
    ".blg",
    ".toc",
    ".fdb_latexmk",
    ".fls",
    ".synctex",
    ".gz",
    ".lof",
    ".lot",
    ".nav",
    ".snm",
    ".vrb",
    ".spl",
}
STATE_FILENAME = ".studio_state.json"


def _studio_dir(project_id: str) -> Path:
    project = load_project(project_id)
    path = Path(project.workspace_path) / "07_export" / "studio"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _template_raw_dir(project_id: str) -> Path:
    project = load_project(project_id)
    return Path(project.workspace_path) / "00_template" / "raw"


def _safe_studio_path(studio_root: Path, rel_path: str) -> Path:
    cleaned = rel_path.strip().replace("\\", "/").lstrip("/")
    if not cleaned or ".." in Path(cleaned).parts or cleaned == STATE_FILENAME:
        raise HTTPException(status_code=400, detail=f"Invalid studio file path: '{rel_path}'")
    if cleaned.startswith("."):
        raise HTTPException(status_code=400, detail="Hidden dotfiles cannot be modified.")
    root_resolved = studio_root.resolve()
    target = (root_resolved / cleaned).resolve()
    if root_resolved != target and root_resolved not in target.parents:
        raise HTTPException(status_code=400, detail="Path escapes studio directory.")
    return target


def _classify_file(path: Path) -> tuple[Literal["tex", "bib", "style", "pdf", "image", "other"], bool]:
    ext = path.suffix.lower()
    if ext == ".tex":
        return "tex", True
    if ext == ".bib":
        return "bib", True
    if ext in {".cls", ".bst", ".sty", ".bbx", ".cbx", ".def", ".cfg"}:
        return "style", True
    if ext == ".pdf":
        return "pdf", False
    if ext in {".png", ".jpg", ".jpeg", ".svg", ".eps", ".webp"}:
        return "image", False
    return "other", ext in EDITABLE_EXTS


def _load_state(studio_root: Path) -> dict:
    sf = studio_root / STATE_FILENAME
    if sf.is_file():
        try:
            return json.loads(sf.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Corrupt %s: %s", STATE_FILENAME, exc)
    return {}


def _save_state(studio_root: Path, state: dict) -> None:
    (studio_root / STATE_FILENAME).write_text(json.dumps(state, indent=2), encoding="utf-8")


def _compiled_pdf_path(studio_root: Path, entry_file: str) -> Path:
    stem = Path(entry_file).stem or "main"
    parent = Path(entry_file).parent
    return studio_root / parent / f"{stem}.pdf"


def _list_studio_files(studio_root: Path, entry_file: str) -> list[StudioFileItem]:
    items: list[StudioFileItem] = []
    compiled_pdf = _compiled_pdf_path(studio_root, entry_file).resolve()
    for p in sorted(studio_root.rglob("*")):
        if not p.is_file():
            continue
        if p.name == STATE_FILENAME or p.name.startswith("."):
            continue
        if p.suffix.lower() in AUX_EXTS or p.name.endswith(".synctex.gz"):
            continue
        if p.resolve() == compiled_pdf:
            continue
        rel = p.relative_to(studio_root).as_posix()
        kind, editable = _classify_file(p)
        items.append(
            StudioFileItem(
                path=rel,
                size_bytes=p.stat().st_size,
                editable=editable,
                kind=kind,
            )
        )
    # Put entry file first, then root .tex/.bib, then sections/, figures/, styles
    def _sort_key(it: StudioFileItem) -> tuple[int, str]:
        if it.path == entry_file:
            return (0, it.path)
        if "/" not in it.path and it.kind == "tex":
            return (1, it.path)
        if it.path.startswith("sections/"):
            return (2, it.path)
        if it.kind == "bib":
            return (3, it.path)
        if it.path.startswith("figures/") or it.kind in ("pdf", "image"):
            return (4, it.path)
        return (5, it.path)

    items.sort(key=_sort_key)
    return items


def _ensure_initialized(project_id: str) -> Path:
    studio_root = _studio_dir(project_id)
    has_tex = any(
        p.suffix.lower() == ".tex" for p in studio_root.rglob("*") if p.is_file()
    )
    if has_tex:
        return studio_root

    outline = load_outline(project_id)
    has_drafted = bool(
        outline
        and any(p.latex_text.strip() for sec in outline.sections for p in sec.paragraphs)
    )
    raw_tpl = _template_raw_dir(project_id)
    has_raw_tex = raw_tpl.is_dir() and any(
        p.suffix.lower() == ".tex" for p in raw_tpl.rglob("*") if p.is_file()
    )

    if not has_drafted and has_raw_tex:
        _sync_from_template_raw(project_id, studio_root)
    else:
        _sync_from_pipeline(project_id, studio_root)
    return studio_root


def _sync_from_pipeline(project_id: str, studio_root: Path) -> str:
    project = load_project(project_id)
    ws_dir = Path(project.workspace_path)
    metadata = load_export_metadata(project_id)
    template = load_template_profile(project_id)
    outline = load_outline(project_id)
    figures = load_figure_specs(project_id)
    bib_text = read_bibtex_text(project_id)

    (studio_root / "sections").mkdir(parents=True, exist_ok=True)
    (studio_root / "figures").mkdir(parents=True, exist_ok=True)

    # Copy style/class assets from uploaded template if present
    raw_tpl_dir = ws_dir / "00_template" / "raw"
    if raw_tpl_dir.is_dir():
        for asset in raw_tpl_dir.rglob("*"):
            if not asset.is_file():
                continue
            if asset.suffix.lower() in {".cls", ".bst", ".sty", ".bbx", ".cbx", ".def", ".cfg"}:
                rel = asset.relative_to(raw_tpl_dir)
                dest = studio_root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(asset, dest)

    figures_by_section: dict[str, list] = {}
    for fig in figures:
        figures_by_section.setdefault(fig.section_id or "04_experiments", []).append(fig)

    main_tex = render_overleaf_main_tex(metadata, template, outline)
    (studio_root / "main.tex").write_text(main_tex, encoding="utf-8")
    (studio_root / "references.bib").write_text(bib_text or "% Empty bibliography\n", encoding="utf-8")

    if outline:
        for sec in outline.sections:
            if sec.id == "00_abstract":
                continue
            sec_tex = render_section_with_figures(sec, figures_by_section)
            (studio_root / "sections" / f"{sec.id}.tex").write_text(sec_tex, encoding="utf-8")

    pdf_src_dir = ws_dir / "06_figures" / "pdf"
    if pdf_src_dir.is_dir():
        for pdf_file in sorted(pdf_src_dir.glob("*.pdf")):
            shutil.copy2(pdf_file, studio_root / "figures" / pdf_file.name)

    state = _load_state(studio_root)
    state["entry_file"] = "main.tex"
    _save_state(studio_root, state)
    return "main.tex"


def _sync_from_template_raw(project_id: str, studio_root: Path) -> str:
    project = load_project(project_id)
    ws_dir = Path(project.workspace_path)
    raw_tpl_dir = ws_dir / "00_template" / "raw"
    if not raw_tpl_dir.is_dir():
        raise HTTPException(
            status_code=400,
            detail="No uploaded template ZIP found in Stage 4 (Template). Upload a .zip first.",
        )

    template = load_template_profile(project_id)
    for item in raw_tpl_dir.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(raw_tpl_dir)
        dest = studio_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dest)

    # Also copy Stage 6 normalized PDF figures into figures/
    pdf_src_dir = ws_dir / "06_figures" / "pdf"
    if pdf_src_dir.is_dir():
        (studio_root / "figures").mkdir(parents=True, exist_ok=True)
        for pdf_file in sorted(pdf_src_dir.glob("*.pdf")):
            shutil.copy2(pdf_file, studio_root / "figures" / pdf_file.name)

    entry = (template.main_tex_sample if template and template.main_tex_sample else "") or "main.tex"
    if not (studio_root / entry).is_file():
        tex_candidates = sorted(
            (p.relative_to(studio_root).as_posix() for p in studio_root.rglob("*.tex")),
            key=len,
        )
        entry = tex_candidates[0] if tex_candidates else "main.tex"

    state = _load_state(studio_root)
    state["entry_file"] = entry
    _save_state(studio_root, state)
    return entry


def parse_latex_diagnostics(log: str, default_file: str) -> list[LatexDiagnostic]:
    """Extract structured file/line errors & warnings from Tectonic / pdfLaTeX output."""
    diagnostics: list[LatexDiagnostic] = []
    seen: set[tuple[str, str, int | None, str]] = set()
    lines = log.splitlines()

    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue

        # Tectonic style: error: file.tex:42: Undefined control sequence
        m_tec = re.match(
            r"^(error|warning):\s*(?:([^:\s]+\.(?:tex|bib|cls|sty)):(\d+):\s*)?(.+)$",
            line,
            re.IGNORECASE,
        )
        if m_tec:
            sev = "error" if m_tec.group(1).lower() == "error" else "warning"
            fname = m_tec.group(2) or default_file
            lineno = int(m_tec.group(3)) if m_tec.group(3) else None
            msg = m_tec.group(4).strip()[:240]
            # Skip generic Tectonic chatter lines
            if msg.lower().startswith(("running ", "rerunning ", "writing ", "downloading ")):
                continue
            key = (sev, fname, lineno, msg)
            if key not in seen:
                seen.add(key)
                diagnostics.append(
                    LatexDiagnostic(severity=sev, file=fname, line=lineno, message=msg)
                )
            continue

        # Classic TeX error: "! Undefined control sequence." followed shortly by "l.42 ..."
        if line.startswith("! "):
            msg = line[2:].strip()[:240]
            lineno = None
            for lookahead in lines[idx + 1 : idx + 6]:
                lm = re.match(r"^\s*l\.(\d+)\b", lookahead)
                if lm:
                    lineno = int(lm.group(1))
                    break
            key = ("error", default_file, lineno, msg)
            if key not in seen:
                seen.add(key)
                diagnostics.append(
                    LatexDiagnostic(severity="error", file=default_file, line=lineno, message=msg)
                )
            continue

        # LaTeX Warning: Citation `foo' on page 1 undefined on input line 28.
        if "Warning:" in line and ("LaTeX" in line or "Package" in line or "BibTeX" in line):
            lm = re.search(r"line\s+(\d+)", line)
            lineno = int(lm.group(1)) if lm else None
            msg = line[:240]
            key = ("warning", default_file, lineno, msg)
            if key not in seen:
                seen.add(key)
                diagnostics.append(
                    LatexDiagnostic(severity="warning", file=default_file, line=lineno, message=msg)
                )

    return diagnostics[:40]


def get_studio_workspace(project_id: str) -> LatexStudioResponse:
    studio_root = _ensure_initialized(project_id)
    state = _load_state(studio_root)
    entry_file = str(state.get("entry_file") or "main.tex")
    if not (studio_root / entry_file).is_file():
        tex_files = [
            p.relative_to(studio_root).as_posix()
            for p in sorted(studio_root.rglob("*.tex"))
            if p.is_file()
        ]
        if tex_files:
            entry_file = "main.tex" if "main.tex" in tex_files else tex_files[0]
            state["entry_file"] = entry_file
            _save_state(studio_root, state)

    pdf_path = _compiled_pdf_path(studio_root, entry_file)
    pdf_ready = pdf_path.is_file() and pdf_path.stat().st_size > 200
    pdf_updated_at = (
        datetime.fromtimestamp(pdf_path.stat().st_mtime, tz=UTC) if pdf_ready else None
    )
    pdf_size_kb = max(1, pdf_path.stat().st_size // 1024) if pdf_ready else 0

    raw_tpl = _template_raw_dir(project_id)
    has_template_zip = raw_tpl.is_dir() and any(
        p.suffix.lower() == ".tex" for p in raw_tpl.rglob("*") if p.is_file()
    )

    raw_diags = state.get("diagnostics") or []
    diags = [LatexDiagnostic.model_validate(d) for d in raw_diags if isinstance(d, dict)]

    return LatexStudioResponse(
        compiler_available=detect_latex_compiler(),
        entry_file=entry_file,
        has_template_zip=has_template_zip,
        files=_list_studio_files(studio_root, entry_file),
        pdf_ready=pdf_ready,
        pdf_updated_at=pdf_updated_at,
        pdf_size_kb=pdf_size_kb,
        last_compile_ok=state.get("last_compile_ok"),
        last_compile_duration_ms=int(state.get("last_compile_duration_ms") or 0),
        last_compile_log=str(state.get("last_compile_log") or ""),
        diagnostics=diags,
    )


def read_studio_file(project_id: str, rel_path: str) -> StudioFileContent:
    studio_root = _ensure_initialized(project_id)
    target = _safe_studio_path(studio_root, rel_path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Studio file '{rel_path}' not found.")
    _, editable = _classify_file(target)
    if not editable:
        raise HTTPException(
            status_code=400, detail=f"Binary file '{rel_path}' cannot be edited as text."
        )
    text = target.read_text(encoding="utf-8", errors="replace")
    return StudioFileContent(
        path=target.relative_to(studio_root.resolve()).as_posix(),
        content=text,
        size_bytes=target.stat().st_size,
    )


def write_studio_file(project_id: str, req: StudioFileWriteRequest) -> StudioFileContent:
    studio_root = _ensure_initialized(project_id)
    target = _safe_studio_path(studio_root, req.path)
    _, editable = _classify_file(target)
    if not editable:
        raise HTTPException(status_code=400, detail=f"Unsupported text file extension: {req.path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = req.content.replace("\r\n", "\n")
    target.write_text(normalized, encoding="utf-8")
    return StudioFileContent(
        path=target.relative_to(studio_root.resolve()).as_posix(),
        content=normalized,
        size_bytes=target.stat().st_size,
    )


def delete_studio_file(project_id: str, rel_path: str) -> LatexStudioResponse:
    studio_root = _ensure_initialized(project_id)
    target = _safe_studio_path(studio_root, rel_path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Studio file '{rel_path}' not found.")
    target.unlink()
    return get_studio_workspace(project_id)


async def sync_studio_workspace(
    project_id: str, req: StudioSyncRequest
) -> LatexStudioResponse:
    studio_root = _studio_dir(project_id)
    if req.mode == "template_raw":
        entry = _sync_from_template_raw(project_id, studio_root)
        msg = f"Imported uploaded template ZIP into LaTeX Studio (entry: {entry})."
    else:
        entry = _sync_from_pipeline(project_id, studio_root)
        msg = f"Synced Quire pipeline drafts, figures & BibTeX into LaTeX Studio (entry: {entry})."
    await event_bus.publish(project_id, stage="export", level="info", message=msg)
    return get_studio_workspace(project_id)


async def compile_studio_pdf(
    project_id: str, req: LatexCompileRequest
) -> LatexCompileResponse:
    studio_root = _ensure_initialized(project_id)
    state = _load_state(studio_root)
    entry_file = (req.entry_file or state.get("entry_file") or "main.tex").strip().replace("\\", "/")
    entry_path = _safe_studio_path(studio_root, entry_file)
    if not entry_path.is_file():
        raise HTTPException(status_code=404, detail=f"Entry file '{entry_file}' not found.")
    entry_rel = entry_path.relative_to(studio_root.resolve()).as_posix()

    compiler = detect_latex_compiler()
    if not compiler:
        msg = "No LaTeX compiler (tectonic or pdflatex) is installed on this server."
        state.update(
            {
                "entry_file": entry_rel,
                "last_compile_ok": False,
                "last_compile_duration_ms": 0,
                "last_compile_log": msg,
                "diagnostics": [
                    LatexDiagnostic(severity="error", file=entry_rel, message=msg).model_dump()
                ],
            }
        )
        _save_state(studio_root, state)
        return LatexCompileResponse(
            ok=False,
            compiler_used=None,
            entry_file=entry_rel,
            pdf_ready=False,
            log=msg,
            diagnostics=[LatexDiagnostic(severity="error", file=entry_rel, message=msg)],
        )

    await event_bus.publish(
        project_id,
        stage="export",
        level="info",
        message=f"Compiling {entry_rel} with {compiler}...",
    )

    t0 = time.perf_counter()
    env = os.environ.copy()
    if compiler == "tectonic":
        cmd = [compiler, "--chatter", "default", entry_rel]
    else:
        cmd = [compiler, "-interaction=nonstopmode", "-file-line-error", entry_rel]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(studio_root),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=120.0)
        timed_out = False
    except TimeoutError:
        proc.kill()
        out_b, err_b = b"", b""
        timed_out = True

    duration_ms = int((time.perf_counter() - t0) * 1000)
    raw_log = (
        f"{compiler} timed out after 120s."
        if timed_out
        else (
            out_b.decode("utf-8", errors="replace")
            + "\n"
            + err_b.decode("utf-8", errors="replace")
        ).strip()
    )
    trimmed_log = raw_log[-12000:]
    pdf_path = _compiled_pdf_path(studio_root, entry_rel)
    pdf_ready = pdf_path.is_file() and pdf_path.stat().st_size > 200
    ok = (not timed_out) and (proc.returncode == 0) and pdf_ready
    pdf_size_kb = max(1, pdf_path.stat().st_size // 1024) if pdf_ready else 0
    diags = parse_latex_diagnostics(trimmed_log, entry_rel)
    if not ok and not any(d.severity == "error" for d in diags):
        diags.insert(
            0,
            LatexDiagnostic(
                severity="error",
                file=entry_rel,
                message=f"{compiler} exited with code {proc.returncode}. See raw log for details.",
            ),
        )

    state.update(
        {
            "entry_file": entry_rel,
            "last_compile_ok": ok,
            "last_compile_duration_ms": duration_ms,
            "last_compile_log": trimmed_log,
            "diagnostics": [d.model_dump() for d in diags],
        }
    )
    _save_state(studio_root, state)

    await event_bus.publish(
        project_id,
        stage="export",
        level="success" if ok else "warning",
        message=(
            f"Compiled {entry_rel} -> {pdf_path.name} ({pdf_size_kb} KB) in {duration_ms}ms."
            if ok
            else f"LaTeX compilation failed for {entry_rel} ({len(diags)} diagnostic(s))."
        ),
    )
    if ok:
        update_stage_status(
            project_id,
            StageId.EXPORT,
            StageStatus.COMPLETED,
            f"Compiled {pdf_path.name} ({pdf_size_kb} KB)",
        )

    return LatexCompileResponse(
        ok=ok,
        compiler_used=compiler,
        entry_file=entry_rel,
        pdf_ready=pdf_ready,
        pdf_size_kb=pdf_size_kb,
        duration_ms=duration_ms,
        log=trimmed_log,
        diagnostics=diags,
    )


def get_studio_pdf_path(project_id: str) -> Path:
    studio_root = _ensure_initialized(project_id)
    state = _load_state(studio_root)
    entry_file = str(state.get("entry_file") or "main.tex")
    pdf_path = _compiled_pdf_path(studio_root, entry_file)
    if not pdf_path.is_file():
        raise HTTPException(
            status_code=404, detail="No compiled PDF yet. Click Compile in LaTeX Studio first."
        )
    return pdf_path


async def pack_studio_zip(project_id: str) -> ExportBuildRecord:
    """Pack the live edited LaTeX Studio workspace into a downloadable Overleaf .zip."""
    studio_root = _ensure_initialized(project_id)
    state = _load_state(studio_root)
    entry_file = str(state.get("entry_file") or "main.tex")
    compiled_pdf = _compiled_pdf_path(studio_root, entry_file).resolve()
    template = load_template_profile(project_id)

    project = load_project(project_id)
    export_dir = Path(project.workspace_path) / "07_export"
    export_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    build_id = f"studio_{stamp}"
    zip_filename = f"{build_id}.zip"
    zip_path = export_dir / zip_filename

    files_in_zip: list[str] = []
    sec_count = 0
    fig_pdf_count = 0
    citation_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(studio_root.rglob("*")):
            if not item.is_file():
                continue
            if item.name == STATE_FILENAME or item.name.startswith("."):
                continue
            if item.suffix.lower() in AUX_EXTS or item.name.endswith(".synctex.gz"):
                continue
            if item.resolve() == compiled_pdf:
                continue
            arcname = item.relative_to(studio_root).as_posix()
            zf.write(item, arcname=arcname)
            files_in_zip.append(arcname)
            if arcname.startswith("sections/") and arcname.endswith(".tex"):
                sec_count += 1
            elif arcname.endswith(".pdf"):
                fig_pdf_count += 1
            elif arcname.endswith(".bib"):
                bib_txt = item.read_text(encoding="utf-8", errors="replace")
                citation_count += len(re.findall(r"^@[a-zA-Z]+\{", bib_txt, re.MULTILINE))

    record = ExportBuildRecord(
        build_id=build_id,
        zip_filename=zip_filename,
        created_at=datetime.now(UTC),
        template_name=template.name if template else "LaTeX Studio",
        section_count=sec_count,
        figure_pdf_count=fig_pdf_count,
        citation_count=citation_count,
        zip_size_kb=max(1, zip_path.stat().st_size // 1024),
        files_in_zip=files_in_zip,
        preflight_passed=bool(state.get("last_compile_ok")),
        compiler_used=detect_latex_compiler(),
        compiler_log=str(state.get("last_compile_log") or "")[-1500:],
    )
    builds = _load_builds(project_id)
    builds.insert(0, record)
    _save_builds(project_id, builds[:20])

    await event_bus.publish(
        project_id,
        stage="export",
        level="success",
        message=f"Packed LaTeX Studio archive {zip_filename} ({record.zip_size_kb} KB, {len(files_in_zip)} files).",
    )
    return record
