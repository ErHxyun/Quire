# Deploying Quire to the Web

This repository supports two clean production deployment modes with zero code changes.

---

## Option A — Vercel Frontend + Railway / Render Backend (Cloud Managed)

Best for zero-ops global hosting with automatic GitHub CI/CD.

### 1. Deploy Backend (`apps/api`) on Railway or Render

- **Railway** (uses root `railway.json` automatically):
  1. Create a new Railway project from your GitHub repository — Railway detects `railway.json` and builds `apps/api/Dockerfile`.
  2. Attach a **Volume** mounted at `/repo/data` (stores PDFs, Markdown, Cards, LaTeX, and Overleaf ZIPs persistently).
  3. Set environment variables:
     - `STUDIO_ACCESS_TOKEN=<strong-random-secret>`
     - `CORS_ORIGINS=https://<your-project>.vercel.app`
     - `CORS_ORIGIN_REGEX=^https://.*\.vercel\.app$`
     - `READER_ENGINE=cloud_rag`
     - `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` (and optional `MINERU_API_KEY` / `MISTRAL_API_KEY`)
  4. Generate a public domain in Railway (e.g. `https://quire-api.up.railway.app`) and verify `/api/health` returns `{"status":"ok"}`.

- **Render** (uses root `render.yaml` Blueprint automatically):
  1. In Render Dashboard → **New** → **Blueprint** → select your GitHub repository.
  2. Render provisions `quire-api` with a 10 GB persistent disk at `/repo/data` and auto-generates `STUDIO_ACCESS_TOKEN`.
  3. Fill in `CORS_ORIGINS` and your LLM API keys.

### 2. Deploy Frontend (`apps/web`) on Vercel

1. Import your GitHub repository in Vercel.
2. Set **Root Directory** to `apps/web` (Framework Preset: Next.js, configured via `apps/web/vercel.json`).
3. Set environment variable:
   ```env
   NEXT_PUBLIC_API_URL=https://quire-api.up.railway.app
   ```
4. Deploy — then open **Settings** in Quire and paste your `STUDIO_ACCESS_TOKEN` once in the browser.

---

## Option B — Single-Server Docker Compose + Automatic HTTPS

Best for personal or lab self-hosting (supports full local PDF storage, `AgentFigureGallery`, `NotebookLM` bridge, and Matplotlib PDF generation on a single VPS).

1. Provision a Linux VPS (2+ vCPU, 4+ GB RAM) with Docker & Docker Compose, and point your domain `A` record (e.g. `quire.yourdomain.com`) to the server IP.
2. Clone your repo and mount `AgentFigureGallery`:
   ```bash
   git clone <your-repo-url> quire && cd quire
   git clone --depth 1 https://github.com/ErHxyun/AgentFigureGallery.git vendor/AgentFigureGallery
   ```
3. Copy `.env.example` to `.env` and configure:
   ```env
   STUDIO_DOMAIN=quire.yourdomain.com
   STUDIO_ACCESS_TOKEN=replace-with-a-strong-random-secret
   CORS_ORIGINS=https://quire.yourdomain.com
   NEXT_PUBLIC_API_URL=https://quire.yourdomain.com
   GEMINI_API_KEY=...
   OPENAI_API_KEY=...
   ANTHROPIC_API_KEY=...
   ```
4. Start the full stack with automatic Caddy Let's Encrypt HTTPS:
   ```bash
   docker compose --profile prod up -d --build
   ```
