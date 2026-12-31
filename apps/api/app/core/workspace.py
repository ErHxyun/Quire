from __future__ import annotations

import json
import logging
import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

logger = logging.getLogger(__name__)

from app.core.config import get_workspaces_dir
from app.schemas.models import (
    ProjectCreateRequest,
    ProjectMeta,
    ProjectWorkspaceResponse,
    StageId,
    StageState,
    StageStatus,
    WorkspaceFileEntry,
    WorkspaceFolderSummary,
)

WORKSPACE_FOLDERS: tuple[tuple[str, str, StageId], ...] = (
    ("00_template", "LaTeX Conference / Journal Template", StageId.TEMPLATE),
    ("01_literature", "Multi-Source Literature & Raw PDFs", StageId.LITERATURE),
    ("02_parsed_md", "Specialized OCR Markdown & Assets", StageId.OCR),
    ("03_knowledge_base", "Per-Paper Cards, Matrix & Research Wiki", StageId.KNOWLEDGE),
    ("04_draft", "Outline, Terminology Lock & LaTeX Drafts", StageId.WRITING),
    ("05_review", "Cross-Model 4D Review Reports & Diffs", StageId.REVIEW),
    ("06_figures", "AgentFigureGallery Bundles, Scripts & PDFs", StageId.FIGURES),
    ("07_export", "Overleaf-Ready LaTeX Export Packages", StageId.EXPORT),
)

DEFAULT_STAGE_SPECS: tuple[tuple[StageId, str, str, str, str | None], ...] = (
    (
        StageId.LITERATURE,
        "W1",
        "Literature Discovery",
        "IEEE / Google Scholar / ACM DL / PubMed / arXiv / S2 / OpenAlex + 2-stage verification",
        "HITL Gate 1: Screen & approve papers",
    ),
    (
        StageId.OCR,
        "W2",
        "PDF -> Markdown OCR",
        "MinerU API / Mistral OCR / Docling CPU + split-pane KaTeX verification",
        None,
    ),
    (
        StageId.KNOWLEDGE,
        "W3",
        "NotebookLM & Knowledge Base",
        "Isolated per-paper innovation cards, verbatim evidence map & Research Wiki",
        None,
    ),
    (
        StageId.TEMPLATE,
        "W4.0",
        "LaTeX Venue Template",
        "Upload ACM / IEEE / NeurIPS template ZIP -> column widths, macros & page budget",
        "Pre-Writing Gate: Upload target venue template",
    ),
    (
        StageId.WRITING,
        "W4",
        "Prompt-Driven LaTeX Writing",
        "Outline, terminology/symbol lock & section-isolated Gemini Neon drafting",
        "HITL Gate 2: Approve outline & terminology lock",
    ),
    (
        StageId.REVIEW,
        "W5",
        "4D Cross-Model Review",
        "GPT-6.3-Astra + Claude Opus 5.5 adversarial audit (Alignment, Logic, Flow, De-AI)",
        None,
    ),
    (
        StageId.FIGURES,
        "W6",
        "AgentFigureGallery & PDFs",
        "Embedded Nature-style gallery, living taste memory, VLM QA & PDF normalizer",
        "HITL Gate 3: Curate figure style references",
    ),
    (
        StageId.EXPORT,
        "W7",
        "Overleaf Export",
        "Assemble main.tex + PDF figures + verified .bib, static preflight & ZIP export",
        None,
    ),
)

STARTER_WRITING_PROMPT = """# Structured Paper Writing Prompt (writing_prompt.md)

Replace or edit this file with your custom structural prompt before launching Stage 4.

## Target Style
- Language: English (rigorous, concise academic prose)
- Formatting: Compile-ready LaTeX fragments matching `00_template/template_profile.json`
- Citation rule: Only cite verified keys present in `01_literature/references.bib`

## Required Section Architecture
1. Abstract (Problem, Gap, Approach, Key Quantitative Findings, Impact)
2. Introduction (Motivation, Concrete Gap, Core Insight, Bulletized Contributions)
3. Related Work (Organized thematically by `03_knowledge_base/synthesis/comparison_matrix.md`)
4. Methodology (Formal problem setup, architecture, design rationale, complexity)
5. Experiments (Datasets, Baselines, Implementation Details, Main Results, Ablations, Analysis)
6. Discussion & Limitations
7. Conclusion
"""

STARTER_TERMINOLOGY_LOCK = """# Canonical Terminology & Symbol Registry (terminology_lock.yaml)
# Enforced during Stage 4 writing, Stage 5 R1/R4 review, and Stage 6 figure axis labeling.

canonical_terms:
  - concept: "Proposed method name"
    preferred: "OurMethod"
    first_use_expand: false
    forbidden_variants: []

symbols: []

metrics_precision:
  accuracy: 2
  f1: 2
"""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    slug = slug[:36] or "paper"
    suffix = uuid.uuid4().hex[:6]
    return f"{slug}-{suffix}"


def _validate_project_id(project_id: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,80}", project_id):
        raise HTTPException(status_code=400, detail="Invalid project_id format")
    return project_id


def get_project_dir(project_id: str) -> Path:
    safe_id = _validate_project_id(project_id)
    root = get_workspaces_dir().resolve()
    target = (root / safe_id).resolve()
    if root not in target.parents:
        raise HTTPException(status_code=400, detail="Invalid project path")
    return target


def _write_project_meta(project_dir: Path, meta: ProjectMeta) -> None:
    meta_file = project_dir / "project.json"
    meta_file.write_text(meta.model_dump_json(indent=2), encoding="utf-8")


def create_project(req: ProjectCreateRequest) -> ProjectMeta:
    now = _utc_now()
    project_id = _slugify(req.title)
    project_dir = get_project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=False)

    # Create standard V2.1 directory tree
    subdirs = [
        "00_template",
        "01_literature/raw_pdfs",
        "02_parsed_md",
        "03_knowledge_base/cards",
        "03_knowledge_base/synthesis",
        "04_draft/sections",
        "05_review",
        "06_figures/data",
        "06_figures/bundles",
        "06_figures/scripts",
        "06_figures/rendered",
        "06_figures/pdf",
        "07_export",
    ]
    for sub in subdirs:
        (project_dir / sub).mkdir(parents=True, exist_ok=True)

    # Seed clean starter state files
    (project_dir / "00_template" / "README.md").write_text(
        f"# Venue Template Workspace\n\nTarget venue preset: `{req.venue_template}`.\n"
        "Upload the official Overleaf LaTeX template `.zip` here before Stage 4 writing.\n",
        encoding="utf-8",
    )
    (project_dir / "01_literature" / "manifest.json").write_text(
        json.dumps({"project_id": project_id, "papers": []}, indent=2),
        encoding="utf-8",
    )
    (project_dir / "01_literature" / "references.bib").write_text(
        "% Verified BibTeX entries populated by Stage 1\n",
        encoding="utf-8",
    )
    (project_dir / "03_knowledge_base" / "research_wiki.md").write_text(
        f"# Research Wiki — {req.title}\n\n"
        f"**Topic**: {req.topic}\n\n"
        "Persistent cross-session memory for verified findings, rejected hypotheses, and key insights.\n",
        encoding="utf-8",
    )
    (project_dir / "04_draft" / "writing_prompt.md").write_text(
        STARTER_WRITING_PROMPT,
        encoding="utf-8",
    )
    (project_dir / "04_draft" / "terminology_lock.yaml").write_text(
        STARTER_TERMINOLOGY_LOCK,
        encoding="utf-8",
    )

    stages = [
        StageState(
            id=stage_id,
            code=code,
            title=title,
            subtitle=subtitle,
            status=StageStatus.PENDING,
            hitl_gate=hitl_gate,
            summary="Ready to initialize",
            updated_at=now,
        )
        for stage_id, code, title, subtitle, hitl_gate in DEFAULT_STAGE_SPECS
    ]

    meta = ProjectMeta(
        id=project_id,
        title=req.title.strip(),
        topic=req.topic.strip(),
        venue_template=req.venue_template.strip(),
        language=req.language,
        description=req.description.strip(),
        workspace_path=str(project_dir),
        created_at=now,
        updated_at=now,
        stages=stages,
    )
    _write_project_meta(project_dir, meta)
    return meta


def load_project(project_id: str) -> ProjectMeta:
    project_dir = get_project_dir(project_id)
    meta_file = project_dir / "project.json"
    if not meta_file.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    return ProjectMeta.model_validate_json(meta_file.read_text(encoding="utf-8"))


def list_projects() -> list[ProjectMeta]:
    root = get_workspaces_dir()
    items: list[ProjectMeta] = []
    for child in root.iterdir():
        meta_file = child / "project.json"
        if child.is_dir() and meta_file.exists():
            try:
                items.append(ProjectMeta.model_validate_json(meta_file.read_text(encoding="utf-8")))
            except (ValidationError, OSError, ValueError) as exc:
                logger.warning("Skipping invalid project metadata in %s: %s", meta_file, exc)
                continue
    items.sort(key=lambda p: p.updated_at, reverse=True)
    return items


def delete_project(project_id: str) -> None:
    project_dir = get_project_dir(project_id)
    if not project_dir.exists():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    shutil.rmtree(project_dir)


def update_stage_status(
    project_id: str,
    stage_id: StageId,
    status: StageStatus,
    summary: str | None = None,
) -> ProjectMeta:
    project = load_project(project_id)
    now = _utc_now()
    for stage in project.stages:
        if stage.id == stage_id:
            stage.status = status
            if summary is not None:
                stage.summary = summary
            stage.updated_at = now
            break
    project.updated_at = now
    _write_project_meta(Path(project.workspace_path), project)
    return project


def get_workspace_tree(project_id: str) -> ProjectWorkspaceResponse:
    project = load_project(project_id)
    project_dir = Path(project.workspace_path)
    folders: list[WorkspaceFolderSummary] = []

    for folder_name, label, stage_id in WORKSPACE_FOLDERS:
        folder_path = project_dir / folder_name
        entries: list[WorkspaceFileEntry] = []
        if folder_path.exists():
            for f in sorted(folder_path.rglob("*")):
                if f.is_file():
                    stat = f.stat()
                    entries.append(
                        WorkspaceFileEntry(
                            relative_path=f.relative_to(folder_path).as_posix(),
                            size_bytes=stat.st_size,
                            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                        )
                    )
        folders.append(
            WorkspaceFolderSummary(
                folder=folder_name,
                label=label,
                stage_id=stage_id,
                file_count=len(entries),
                files=entries,
            )
        )

    return ProjectWorkspaceResponse(
        project_id=project.id,
        workspace_path=str(project_dir),
        folders=folders,
    )
