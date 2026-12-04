"""Delivery of trace data to the TraceLens backend.

Exports never raise into the instrumented application: failures are logged and
dropped after a few retries.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx

logger = logging.getLogger("tracelens")

Payload = dict[str, Any]


class Transport(Protocol):
    def send(self, payload: Payload) -> None: ...


class HttpTransport:
    """POSTs payloads to ``{endpoint}/api/v1/traces``."""

    def __init__(self, endpoint: str, timeout: float = 5.0, headers: dict[str, str] | None = None) -> None:
        self.url = endpoint.rstrip("/") + "/api/v1/traces"
        self._client = httpx.Client(timeout=timeout, headers=headers)

    def send(self, payload: Payload) -> None:
        response = self._client.post(self.url, json=payload)
        if response.status_code >= 400:
            raise RuntimeError(f"TraceLens backend returned {response.status_code}: {response.text[:500]}")

    def close(self) -> None:
        self._client.close()


class CallableTransport:
    def __init__(self, fn: Callable[[Payload], Any]) -> None:
        self.fn = fn

    def send(self, payload: Payload) -> None:
        self.fn(payload)


def merge_payloads(payloads: list[Payload]) -> list[Payload]:
    """Coalesce queued payloads per trace, keeping the latest snapshot of each span."""
    merged: dict[str, Payload] = {}
    order: list[str] = []
    for payload in payloads:
        trace_id = payload["trace"]["id"]
        if trace_id not in merged:
            merged[trace_id] = {"trace": dict(payload["trace"]), "spans": {}}
            order.append(trace_id)
        target = merged[trace_id]
        target["trace"].update(payload["trace"])
        for span in payload.get("spans", []):
            target["spans"][span["id"]] = span
    return [
        {"trace": merged[t]["trace"], "spans": list(merged[t]["spans"].values())} for t in order
    ]


class Exporter:
    """Sends payloads either synchronously or from a background worker thread."""

    def __init__(
        self,
        transport: Transport,
        *,
        background: bool = True,
        max_retries: int = 3,
        retry_backoff: float = 0.2,
        max_queue: int = 10_000,
    ) -> None:
        self.transport = transport
        self.background = background
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self.failed_payloads = 0
        self._queue: queue.Queue[Payload | None] = queue.Queue(maxsize=max_queue)
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._closed = False

    def submit(self, payload: Payload) -> None:
        if self._closed:
            return
        if not self.background:
            self._send(payload)
            return
        self._ensure_worker()
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            self.failed_payloads += 1
            logger.warning("TraceLens export queue full; dropping trace data")

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="tracelens-exporter", daemon=True)
                self._worker.start()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            batch = [item]
            # Drain whatever else is queued so live updates are coalesced.
            while True:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            stop = any(p is None for p in batch)
            payloads = [p for p in batch if p is not None]
            try:
                for payload in merge_payloads(payloads):
                    self._send(payload)
            finally:
                for _ in batch:
                    self._queue.task_done()
            if stop:
                return

    def _send(self, payload: Payload) -> None:
        for attempt in range(self.max_retries + 1):
            try:
                self.transport.send(payload)
                return
            except Exception as exc:  # noqa: BLE001
                if attempt >= self.max_retries:
                    self.failed_payloads += 1
                    logger.warning("TraceLens export failed after %d attempts: %s", attempt + 1, exc)
                    return
                time.sleep(self.retry_backoff * (2**attempt))

    def flush(self, timeout: float = 10.0) -> bool:
        """Block until queued payloads are delivered. Returns False on timeout."""
        if not self.background or self._worker is None:
            return True
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks:
            if time.monotonic() > deadline:
                return False
            time.sleep(0.01)
        return True

    def shutdown(self, timeout: float = 10.0) -> None:
        if self._closed:
            return
        self.flush(timeout)
        self._closed = True
        if self._worker is not None and self._worker.is_alive():
            self._queue.put(None)
            self._worker.join(timeout)
        close = getattr(self.transport, "close", None)
        if callable(close):
            close()
