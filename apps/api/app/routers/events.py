from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.events import event_bus
from app.core.workspace import load_project
from app.schemas.models import PipelineEvent

router = APIRouter(prefix="/api/projects", tags=["events"])


def _format_sse(event: PipelineEvent) -> str:
    return f"id: {event.id}\nevent: pipeline\ndata: {event.model_dump_json()}\n\n"


@router.get("/{project_id}/events")
async def stream_project_events(project_id: str, request: Request) -> StreamingResponse:
    load_project(project_id)

    async def event_generator():
        queue = event_bus.register(project_id)
        try:
            for old in event_bus.get_history(project_id, limit=50):
                if await request.is_disconnected():
                    return
                yield _format_sse(old)

            while True:
                if await request.is_disconnected():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield _format_sse(event)
                except TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            return
        finally:
            event_bus.unregister(project_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
