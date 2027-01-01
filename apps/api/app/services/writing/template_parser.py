from __future__ import annotations

import io
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.schemas.writing import TemplateProfile

TEMPLATE_PRESETS: dict[str, dict[str, Any]] = {
    "acm_sigconf": {
        "preset_id": "acm_sigconf",
        "name": "ACM sigconf (acmart — KDD, SIGMOD, CCS, WWW, CHI)",
        "document_class": "acmart",
        "class_options": "sigconf",
        "columns": 2,
        "single_col_width_in": 3.33,
        "double_col_width_in": 7.0,
        "citation_command": r"\citep",
        "bib_style": "ACM-Reference-Format",
        "page_limit": 9,
        "target_word_budget": 7500,
        "required_blocks": ["CCSXML", "ccsdesc", "keywords", "acks"],
        "packages": ["booktabs", "amsmath", "graphicx", "hyperref"],
    },
    "ieee_conference": {
        "preset_id": "ieee_conference",
        "name": "IEEE Conference (IEEEtran — ICRA, INFOCOM, ICDM, S&P)",
        "document_class": "IEEEtran",
        "class_options": "conference",
        "columns": 2,
        "single_col_width_in": 3.5,
        "double_col_width_in": 7.16,
        "citation_command": r"\cite",
        "bib_style": "IEEEtran",
        "page_limit": 8,
        "target_word_budget": 6500,
        "required_blocks": ["IEEEkeywords"],
        "packages": ["cite", "amsmath", "amssymb", "graphicx", "booktabs"],
    },
    "ieee_transactions": {
        "preset_id": "ieee_transactions",
        "name": "IEEE Transactions / Journal (IEEEtran — TPAMI, TKDE, TVCG)",
        "document_class": "IEEEtran",
        "class_options": "journal",
        "columns": 2,
        "single_col_width_in": 3.5,
        "double_col_width_in": 7.16,
        "citation_command": r"\cite",
        "bib_style": "IEEEtran",
        "page_limit": 14,
        "target_word_budget": 10500,
        "required_blocks": ["IEEEkeywords", "IEEEbiography"],
        "packages": ["cite", "amsmath", "amssymb", "graphicx", "booktabs"],
    },
    "neurips": {
        "preset_id": "neurips",
        "name": "NeurIPS (neurips_2025 single-column)",
        "document_class": "article",
        "class_options": "",
        "columns": 1,
        "single_col_width_in": 5.5,
        "double_col_width_in": 5.5,
        "citation_command": r"\citep",
        "bib_style": "plainnat",
        "page_limit": 9,
        "target_word_budget": 7000,
        "required_blocks": ["Limitations", "Broader Impact"],
        "packages": ["neurips_2025", "booktabs", "amsmath", "graphicx", "hyperref"],
    },
    "iclr": {
        "preset_id": "iclr",
        "name": "ICLR (iclr2026_conference single-column)",
        "document_class": "article",
        "class_options": "",
        "columns": 1,
        "single_col_width_in": 5.5,
        "double_col_width_in": 5.5,
        "citation_command": r"\citep",
        "bib_style": "iclr2026_conference",
        "page_limit": 10,
        "target_word_budget": 7500,
        "required_blocks": ["Reproducibility Statement"],
        "packages": ["iclr2026_conference", "booktabs", "amsmath", "graphicx", "hyperref"],
    },
    "cvpr": {
        "preset_id": "cvpr",
        "name": "CVPR / ICCV (two-column)",
        "document_class": "article",
        "class_options": "10pt,twocolumn,letterpaper",
        "columns": 2,
        "single_col_width_in": 3.25,
        "double_col_width_in": 6.875,
        "citation_command": r"\cite",
        "bib_style": "ieeenat_fullname",
        "page_limit": 8,
        "target_word_budget": 6500,
        "required_blocks": [],
        "packages": ["cvpr", "booktabs", "amsmath", "graphicx", "hyperref"],
    },
    "springer_lncs": {
        "preset_id": "springer_lncs",
        "name": "Springer LNCS (llncs single-column)",
        "document_class": "llncs",
        "class_options": "runningheads",
        "columns": 1,
        "single_col_width_in": 4.8,
        "double_col_width_in": 4.8,
        "citation_command": r"\cite",
        "bib_style": "splncs04",
        "page_limit": 15,
        "target_word_budget": 7500,
        "required_blocks": ["keywords"],
        "packages": ["graphicx", "amsmath", "booktabs"],
    },
    "elsevier_elsarticle": {
        "preset_id": "elsevier_elsarticle",
        "name": "Elsevier Journal (elsarticle — Smart Health, MedIA, PR)",
        "document_class": "elsarticle",
        "class_options": "preprint,12pt",
        "columns": 1,
        "single_col_width_in": 5.5,
        "double_col_width_in": 5.5,
        "citation_command": r"\cite",
        "bib_style": "elsarticle-num",
        "page_limit": 20,
        "target_word_budget": 9500,
        "required_blocks": ["frontmatter", "keyword"],
        "packages": ["amsmath", "amssymb", "booktabs"],
        "journal_name": "Smart Health",
    },
}


def list_template_presets() -> list[dict[str, Any]]:
    return list(TEMPLATE_PRESETS.values())


def build_preset_profile(preset_id: str) -> TemplateProfile:
    spec = TEMPLATE_PRESETS.get(preset_id)
    if spec is None:
        raise HTTPException(status_code=400, detail=f"Unknown template preset '{preset_id}'")
    return TemplateProfile(
        **spec,
        uploaded_files=[],
        main_tex_sample="",
        source="preset",
        confirmed=True,
        updated_at=datetime.now(UTC),
    )


def _strip_tex_comments(tex_content: str) -> str:
    """Remove unescaped LaTeX % line comments so commented boilerplate never skews inference."""
    return re.sub(r"(?<!\\)%[^\n]*", "", tex_content)


def _score_main_tex_candidate(rel: str, content: str) -> tuple[int, int]:
    """Rank candidate .tex entry points (higher score wins; shorter path breaks ties)."""
    active = _strip_tex_comments(content)
    if r"\documentclass" not in active:
        return (-1, -len(rel))

    score = 0
    if re.search(r"\\(?:input|include)\{[^}]+\}", active):
        score += 100
    j_match = re.search(r"\\journal\{([^}]+)\}", active)
    if j_match and j_match.group(1).strip().lower() not in ("", "nuclear physics b"):
        score += 50
    t_match = re.search(r"\\title\{([^}]+)\}", active)
    if t_match and t_match.group(1).strip().lower() not in ("", "title", "article title"):
        score += 30
    low = rel.lower()
    if "main" in low:
        score += 15
    if "/" not in rel:
        score += 10
    return (score, -len(rel))


def _infer_layout_from_tex(tex_content: str, file_names: list[str]) -> dict[str, Any]:
    """Inspect uploaded Overleaf LaTeX template source to infer exact class, widths, macros & blocks."""
    active_tex = _strip_tex_comments(tex_content)

    doc_match = re.search(
        r"\\documentclass(?:\[(?P<opts>[^\]]*)\])?\{(?P<cls>[^}]+)\}",
        active_tex,
    )
    doc_class = doc_match.group("cls").strip() if doc_match else "article"
    class_opts = doc_match.group("opts").strip() if (doc_match and doc_match.group("opts")) else ""

    bib_match = re.search(r"\\bibliographystyle\{([^}]+)\}", active_tex)
    bib_style = bib_match.group(1).strip() if bib_match else ""

    journal_match = re.search(r"\\journal\{([^}]+)\}", active_tex)
    journal_name = journal_match.group(1).strip() if journal_match else ""
    if journal_name.lower() == "nuclear physics b":
        journal_name = ""

    packages = sorted(
        {
            pkg.strip()
            for grp in re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", active_tex)
            for pkg in grp.split(",")
            if pkg.strip()
        }
    )

    low_cls = doc_class.lower()
    low_opts = class_opts.lower()
    all_files_lower = " ".join(file_names).lower()

    # Default sensible fallback
    preset_key = "custom_zip"
    columns = (
        2 if ("twocolumn" in low_opts or "sigconf" in low_opts or "conference" in low_opts) else 1
    )
    single_w = 3.33 if columns == 2 else 5.5
    double_w = 7.0 if columns == 2 else 5.5
    cite_cmd = (
        r"\citep"
        if (r"\citep" in active_tex or "natbib" in packages or low_cls == "acmart")
        else r"\cite"
    )
    required_blocks: list[str] = []
    page_limit = 8
    word_budget = 6500
    name = f"Uploaded Template ({doc_class})"

    if low_cls in ("elsarticle", "cas-sc", "cas-dc") or "elsarticle.cls" in all_files_lower:
        preset_key = "elsevier_elsarticle"
        is_two_col = "twocolumn" in low_opts or "5p" in low_opts or low_cls == "cas-dc"
        columns = 2 if is_two_col else 1
        single_w = 3.45 if is_two_col else 5.5
        double_w = 7.15 if is_two_col else 5.5
        bib_style = bib_style or ("elsarticle-harv" if "authoryear" in low_opts else "elsarticle-num")
        is_author_year = "authoryear" in low_opts or "harv" in bib_style.lower()
        cite_cmd = r"\citep" if is_author_year else r"\cite"
        required_blocks = ["frontmatter", "keyword"]
        page_limit = 20
        word_budget = 9500
        if journal_name:
            name = f"Elsevier {journal_name} ({doc_class}[{class_opts or 'preprint,12pt'}])"
        else:
            name = f"Uploaded Elsevier Template ({doc_class}[{class_opts or 'preprint,12pt'}])"
    elif low_cls == "acmart" or "acmart.cls" in all_files_lower:
        preset_key = "acm_sigconf"
        name = f"Uploaded ACM Template ({doc_class}[{class_opts or 'sigconf'}])"
        is_single = "manuscript" in low_opts or "acmsmall" in low_opts
        columns = 1 if is_single else 2
        single_w = 5.5 if is_single else 3.33
        double_w = 5.5 if is_single else 7.0
        cite_cmd = r"\citep"
        bib_style = bib_style or "ACM-Reference-Format"
        required_blocks = ["CCSXML", "ccsdesc", "keywords", "acks"]
        page_limit = 9
        word_budget = 7500
    elif low_cls == "ieeetran" or "ieeetran.cls" in all_files_lower:
        is_journal = "journal" in low_opts
        preset_key = "ieee_transactions" if is_journal else "ieee_conference"
        name = f"Uploaded IEEE Template ({doc_class}[{class_opts or 'conference'}])"
        columns = 2
        single_w = 3.5
        double_w = 7.16
        cite_cmd = r"\cite"
        bib_style = bib_style or "IEEEtran"
        required_blocks = ["IEEEkeywords"] + (["IEEEbiography"] if is_journal else [])
        page_limit = 14 if is_journal else 8
        word_budget = 10500 if is_journal else 6500
    elif "neurips" in all_files_lower or any("neurips" in p.lower() for p in packages):
        preset_key = "neurips"
        name = "Uploaded NeurIPS Template"
        columns = 1
        single_w = 5.5
        double_w = 5.5
        cite_cmd = r"\citep"
        bib_style = bib_style or "plainnat"
        required_blocks = ["Limitations", "Broader Impact"]
        page_limit = 9
        word_budget = 7000
    elif "iclr" in all_files_lower or any("iclr" in p.lower() for p in packages):
        preset_key = "iclr"
        name = "Uploaded ICLR Template"
        columns = 1
        single_w = 5.5
        double_w = 5.5
        cite_cmd = r"\citep"
        bib_style = bib_style or "iclr2026_conference"
        required_blocks = ["Reproducibility Statement"]
        page_limit = 10
        word_budget = 7500
    elif "cvpr" in all_files_lower or "iccv" in all_files_lower:
        preset_key = "cvpr"
        name = "Uploaded CVPR/ICCV Template"
        columns = 2
        single_w = 3.25
        double_w = 6.875
        cite_cmd = r"\cite"
        bib_style = bib_style or "ieeenat_fullname"
        page_limit = 8
        word_budget = 6500
    elif low_cls == "llncs" or "llncs.cls" in all_files_lower:
        preset_key = "springer_lncs"
        name = "Uploaded Springer LNCS Template"
        columns = 1
        single_w = 4.8
        double_w = 4.8
        cite_cmd = r"\cite"
        bib_style = bib_style or "splncs04"
        required_blocks = ["keywords"]
        page_limit = 15
        word_budget = 7500

    # Also detect required blocks directly in active sample .tex
    for block in ("CCSXML", "IEEEkeywords", "keywords", "keyword", "frontmatter"):
        if block in active_tex and block not in required_blocks:
            required_blocks.append(block)

    return {
        "preset_id": preset_key,
        "name": name,
        "document_class": doc_class,
        "class_options": class_opts,
        "columns": columns,
        "single_col_width_in": single_w,
        "double_col_width_in": double_w,
        "citation_command": cite_cmd,
        "bib_style": bib_style or "plain",
        "page_limit": page_limit,
        "target_word_budget": word_budget,
        "required_blocks": required_blocks,
        "packages": packages,
        "journal_name": journal_name,
    }


def extract_and_parse_template_zip(template_dir: Path, raw_bytes: bytes) -> TemplateProfile:
    """Safely unpack an Overleaf/conference LaTeX template ZIP and extract template_profile.json."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file is not a valid .zip LaTeX template archive.",
        ) from exc

    raw_dir = template_dir / "raw"
    if raw_dir.exists():
        shutil.rmtree(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)

    extracted: list[str] = []
    with zf:
        for member in zf.namelist():
            if member.endswith("/") or member.startswith("__MACOSX/"):
                continue
            parts = Path(member).parts
            if ".." in parts or Path(member).is_absolute():
                continue
            dest = (raw_dir / member).resolve()
            if raw_dir.resolve() not in dest.parents:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(member))
            extracted.append(dest.relative_to(raw_dir).as_posix())

    if not extracted:
        raise HTTPException(status_code=400, detail="ZIP archive contained no extractable files.")

    # Locate primary .tex entry point (prefer active multi-file manuscripts over boilerplate samples)
    main_tex_rel = ""
    main_tex_content = ""
    tex_files = [f for f in extracted if f.lower().endswith(".tex")]
    best_score = (-1, -10**9)
    for rel in tex_files:
        content = (raw_dir / rel).read_text(encoding="utf-8", errors="replace")
        score = _score_main_tex_candidate(rel, content)
        if score[0] >= 0 and score > best_score:
            best_score = score
            main_tex_rel = rel
            main_tex_content = content
    if not main_tex_content and tex_files:
        main_tex_rel = min(tex_files, key=len)
        main_tex_content = (raw_dir / main_tex_rel).read_text(encoding="utf-8", errors="replace")

    inferred = _infer_layout_from_tex(main_tex_content, extracted)
    return TemplateProfile(
        **inferred,
        uploaded_files=sorted(extracted),
        main_tex_sample=main_tex_rel,
        source="uploaded_zip",
        confirmed=True,
        updated_at=datetime.now(UTC),
    )
