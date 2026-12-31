# Quire

End-to-end **Academic Paper-Writing Workbench** designed for VS Code development and web deployment — from multi-source literature acquisition and OCR, through NotebookLM deep synthesis, template-aware LaTeX drafting, cross-model 4-dimensional peer review, and `AgentFigureGallery` PDF plotting, to Overleaf-ready `.zip` export.

## Architecture

- `apps/api`: Python 3.13 + FastAPI + Pydantic v2 + SSE real-time pipeline event bus (`uv` managed)
- `apps/web`: Next.js (App Router + TypeScript + Tailwind CSS) 7-stage academic studio frontend
- `vendor/AgentFigureGallery`: External scientific figure reference gallery & visual taste memory (`https://github.com/ErHxyun/AgentFigureGallery.git`, mounted in Step 6)
- `data/workspaces/<project_id>/`: File-system-as-state Git-auditable paper workspace (`00_template` through `07_export`)

## Quick Start (Local Development)

### 1. Backend (`apps/api`)
```powershell
cd "apps/api"
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 2. Frontend (`apps/web`)
```powershell
cd "apps/web"
npm install
npm run dev
```

Open `http://localhost:3000` in your browser (or press `F5` / run VS Code task **`Dev: Full Stack (API + Web)`** inside VS Code).

## Step-by-Step Build Progress

- [x] **Step 0**: Monorepo scaffold, FastAPI workspace & settings API, SSE event bus, Next.js Studio shell, VS Code debug configs
- [x] **Step 1**: W1 Multi-source literature search (IEEE / Google Scholar / ACM DL / PubMed / arXiv / S2 / OpenAlex / DBLP), 2-stage verification, HITL triage, BibTeX import & verified PDF download
- [x] **Step 2**: W2 Specialized OCR (MinerU Cloud API v4 / Mistral OCR / PyMuPDF Local CPU / Docling CPU), cleaner, quality grading & split-pane PDF/KaTeX Markdown inspector
- [x] **Step 3**: W3 NotebookLM isolated per-paper synthesis (`nlm` bridge) + Cloud Grounded RAG + dual-layer KB (`cards/*.md`, verbatim evidence map, comparison matrix, glossary candidates & `research_wiki.md`)
- [x] **Step 4**: W4.0 Pre-writing LaTeX template uploader/parser (ACM / IEEE / NeurIPS / CVPR), `terminology_lock.yaml`, `writing_prompt.md`, and strict **paragraph-by-paragraph** Gemini Neon LaTeX studio with instant pre-lint
- [x] **Step 5**: W5 Cross-model 4D adversarial review (GPT-6.3-Astra + Claude Opus 5.5) with deterministic R1–R4 scanners, AI-cliché density meter, TeX-safe protected tokens, priority arbitration & Diff console
- [x] **Step 6**: W6 External `ErHxyun/AgentFigureGallery` style wall & taste memory (`LIVING_STYLE_GUIDE.md`), reproducible Matplotlib vector PDF plotter, VLM visual QA & mandatory Stage 6D PDF normalizer (PNG/JPG/SVG $\rightarrow$ tight Overleaf PDF)
- [x] **Step 7**: W7 Overleaf-ready LaTeX packager (`main.tex` + `.cls/.bst` + `sections/*.tex` + `figures/*.pdf` + `references.bib`), static/compiler preflight, optional `STUDIO_ACCESS_TOKEN` web auth & Caddy HTTPS Docker deployment (`deploy/DEPLOYMENT.md`)
