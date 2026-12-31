from __future__ import annotations

import secrets
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_setting


class StudioAccessMiddleware(BaseHTTPMiddleware):
    """
    Optional single-token access guard for public web deployment.
    - Local dev (STUDIO_ACCESS_TOKEN blank): zero friction, open on localhost.
    - Public web (STUDIO_ACCESS_TOKEN set): protects all /api/* routes except /api/health.
    """

    async def dispatch(self, request: Request, call_next: Any):
        expected = get_setting("STUDIO_ACCESS_TOKEN").strip()
        if not expected:
            return await call_next(request)

        path = request.url.path
        if request.method == "OPTIONS" or not path.startswith("/api") or path == "/api/health":
            return await call_next(request)

        provided = (
            request.headers.get("x-studio-token") or request.query_params.get("token") or ""
        ).strip()
        if not provided or not secrets.compare_digest(provided, expected):
            return JSONResponse(
                status_code=401,
                content={
                    "detail": "Studio access token required. Supply X-Studio-Token header or ?token= query param."
                },
            )
        return await call_next(request)
