"""Live trace updates over Server-Sent Events."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import httpx

from app.services.live import TraceBroker
from tracelens import TraceLens


def test_broker_fanout_and_unsubscribe():
    async def scenario():
        broker = TraceBroker()
        specific = broker.subscribe("t1")
        everything = broker.subscribe("*")
        other = broker.subscribe("t2")
        delivered = await broker.publish("t1", {"type": "update"})
        assert delivered == 2
        assert specific.get_nowait() == {"type": "update"}
        assert everything.get_nowait() == {"type": "update"}
        assert other.empty()
        broker.unsubscribe("t1", specific)
        assert broker.subscriber_count("t1") == 0

    asyncio.run(scenario())


def _read_sse(response: httpx.Response, sink: list, ready: threading.Event) -> None:
    event, data = None, []
    for line in response.iter_lines():
        if line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data.append(line.split(":", 1)[1].strip())
        elif line == "" and event:
            sink.append((event, json.loads("\n".join(data))))
            if event == "snapshot":
                ready.set()
            event, data = None, []


def test_sse_stream_delivers_running_and_completed_spans(live_server):
    client = TraceLens(endpoint=live_server, mode="live", background=False)
    trace = client.trace("live_stream_test")
    trace.start()  # live mode: creates the trace immediately

    events: list = []
    ready = threading.Event()
    with httpx.Client(timeout=15) as http:
        with http.stream("GET", f"{live_server}/api/v1/traces/{trace.id}/stream", params={"max_updates": 3}) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            reader = threading.Thread(target=_read_sse, args=(response, events, ready), daemon=True)
            reader.start()
            assert ready.wait(5), "no snapshot received"

            with trace.span("llm_invocation") as span:  # update 1: running span
                time.sleep(0.05)
                span.record_llm(model="mock", response_text="hi")
            # update 2: completed span; update 3: trace finished
            trace.end()
            reader.join(10)

    kinds = [e[0] for e in events]
    assert kinds == ["snapshot", "update", "update", "update"]
    snapshot = events[0][1]
    assert snapshot["trace"]["status"] == "running" and snapshot["spans"] == []
    first, second, final = (e[1] for e in events[1:])
    assert first["spans"][0]["status"] == "running" and first["spans"][0]["end_time"] is None
    assert second["spans"][0]["status"] == "success"
    assert second["spans"][0]["llm"]["response_text"] == "hi"
    assert final["trace"]["status"] == "success"


def test_sse_unknown_trace_404(live_server):
    response = httpx.get(f"{live_server}/api/v1/traces/00000000-0000-0000-0000-000000000000/stream")
    assert response.status_code == 404


def test_history_does_not_require_streaming(live_server):
    """Historical inspection works with plain GETs after the run finished."""
    client = TraceLens(endpoint=live_server, background=True)
    with client.trace("historical") as trace:
        with trace.span("step"):
            pass
    assert client.flush(5)
    spans = httpx.get(f"{live_server}/api/v1/traces/{trace.id}/spans").json()
    assert spans["total"] == 1
