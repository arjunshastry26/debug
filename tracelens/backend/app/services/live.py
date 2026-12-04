"""In-process publish/subscribe broker for live trace streaming (SSE).

Subscribers register for a trace id (or ``*`` for all traces) and receive the spans
touched by every ingestion request. The broker lives in the API process; historical
inspection never depends on it.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

logger = logging.getLogger(__name__)

ALL = "*"


class TraceBroker:
    def __init__(self, max_queue: int = 1000) -> None:
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._max_queue = max_queue

    def subscribe(self, trace_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._max_queue)
        self._subscribers[trace_id].add(queue)
        return queue

    def unsubscribe(self, trace_id: str, queue: asyncio.Queue) -> None:
        subscribers = self._subscribers.get(trace_id)
        if subscribers is not None:
            subscribers.discard(queue)
            if not subscribers:
                self._subscribers.pop(trace_id, None)

    def subscriber_count(self, trace_id: str) -> int:
        return len(self._subscribers.get(trace_id, ()))

    async def publish(self, trace_id: str, message: dict[str, Any]) -> int:
        delivered = 0
        for key in (trace_id, ALL):
            for queue in list(self._subscribers.get(key, ())):
                try:
                    queue.put_nowait(message)
                    delivered += 1
                except asyncio.QueueFull:
                    logger.warning("dropping live update for slow subscriber on %s", key)
        return delivered


broker = TraceBroker()
