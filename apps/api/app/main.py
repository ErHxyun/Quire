from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.auth import StudioAccessMiddleware
from app.core.config import get_cors_origin_regex, get_cors_origins
from app.routers import (
    events,
    export,
    figures,
    health,
    knowledge,
    literature,
    ocr,
    projects,
    review,
    settings,
    writing,
)

app = FastAPI(
    title="Quire API",
    version="1.0.0",
    description="Agentic academic paper-writing backend with file-system state and SSE streaming.",
)

app.add_middleware(StudioAccessMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_origin_regex=get_cors_origin_regex(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(projects.router)
app.include_router(literature.router)
app.include_router(ocr.router)
app.include_router(knowledge.router)
app.include_router(writing.router)
app.include_router(review.router)
app.include_router(figures.router)
app.include_router(export.router)
app.include_router(events.router)
app.include_router(settings.router)
