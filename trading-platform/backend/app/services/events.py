"""In-process async event bus feeding WebSocket clients (swap for Redis pub/sub when scaling out)."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any


class EventBus:
    def __init__(self, history: int = 200):
        self._subs: set[asyncio.Queue] = set()
        self.recent: list[dict] = []
        self.history = history

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, topic: str, data: Any) -> None:
        evt = {"topic": topic, "ts": datetime.now(UTC).isoformat(), "data": data}
        self.recent.append(evt)
        self.recent = self.recent[-self.history:]
        for q in list(self._subs):
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                pass

    @staticmethod
    def dumps(evt: dict) -> str:
        return json.dumps(evt, default=str)


bus = EventBus()
