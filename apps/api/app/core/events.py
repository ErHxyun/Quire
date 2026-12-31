from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from app.core.workspace import get_project_dir
from app.schemas.models import PipelineEvent

logger = logging.getLogger(__name__)


class EventBus:
    """Per-project async SSE event bus with bounded memory + disk JSONL persistence."""

    def __init__(self, max_history: int = 200) -> None:
        self._max_history = max_history
        self._history: dict[str, deque[PipelineEvent]] = defaultdict(
            lambda: deque(maxlen=max_history)
        )
        self._subscribers: dict[str, set[asyncio.Queue[PipelineEvent]]] = defaultdict(set)

    def _log_path(self, project_id: str):
        return get_project_dir(project_id) / "events.jsonl"

    def get_history(self, project_id: str, limit: int = 100) -> list[PipelineEvent]:
        if self._history[project_id]:
            return list(self._history[project_id])[-limit:]
        log_file = self._log_path(project_id)
        if not log_file.exists():
            return []
        events: list[PipelineEvent] = []
        for line in log_file.read_text(encoding="utf-8").splitlines()[-limit:]:
            if not line.strip():
                continue
            try:
                events.append(PipelineEvent.model_validate_json(line))
            except (ValidationError, ValueError) as exc:
                logger.warning("Skipping malformed event log entry: %s", exc)
                continue
        for ev in events:
            self._history[project_id].append(ev)
        return events

    async def publish(
        self,
        project_id: str,
        stage: str,
        message: str,
        level: str = "info",
        payload: dict[str, Any] | None = None,
    ) -> PipelineEvent:
        event = PipelineEvent(
            id=uuid.uuid4().hex[:12],
            project_id=project_id,
            stage=stage,
            level=level,
            message=message,
            timestamp=datetime.now(UTC),
            payload=payload or {},
        )
        self._history[project_id].append(event)

        # Persist to project workspace JSONL if workspace exists
        log_file = self._log_path(project_id)
        if log_file.parent.exists():
            with log_file.open("a", encoding="utf-8") as fp:
                fp.write(event.model_dump_json() + "\n")

        for queue in list(self._subscribers[project_id]):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event

    def register(self, project_id: str) -> asyncio.Queue[PipelineEvent]:
        queue: asyncio.Queue[PipelineEvent] = asyncio.Queue(maxsize=256)
        self._subscribers[project_id].add(queue)
        return queue

    def unregister(self, project_id: str, queue: asyncio.Queue[PipelineEvent]) -> None:
        self._subscribers[project_id].discard(queue)

    async def subscribe(self, project_id: str) -> AsyncIterator[PipelineEvent]:
        queue = self.register(project_id)
        try:
            # Replay recent events on initial connect
            for old in self.get_history(project_id, limit=50):
                yield old
            while True:
                event = await queue.get()
                yield event
        finally:
            self.unregister(project_id, queue)


event_bus = EventBus()
