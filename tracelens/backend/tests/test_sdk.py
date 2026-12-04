"""SDK: trace/span creation, nesting, durations, exceptions, export, propagation."""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
import uuid

import pytest

import tracelens
from tracelens import TraceLens
from tracelens.exporter import merge_payloads


def make_client(**kwargs) -> tuple[TraceLens, list[dict]]:
    sent: list[dict] = []
    kwargs.setdefault("background", False)
    return TraceLens(transport=sent.append, **kwargs), sent


def spans_by_name(payload: dict) -> dict[str, dict]:
    return {s["name"]: s for s in payload["spans"]}


def test_trace_and_span_ids_generated():
    client, sent = make_client()
    with client.trace("customer_query", input={"q": "hi"}) as trace:
        with trace.span("prompt_construction") as span:
            span.set_output("prompt")
    assert isinstance(trace.id, uuid.UUID) and isinstance(span.id, uuid.UUID)
    assert len(sent) == 1
    payload = sent[0]
    assert payload["trace"]["id"] == str(trace.id)
    assert payload["trace"]["status"] == "success"
    assert payload["trace"]["input"] == {"q": "hi"}
    s = payload["spans"][0]
    assert s["span_type"] == "prompt_construction"  # inferred from the name
    assert s["output"] == "prompt"
    assert s["sequence"] == 1


def test_nested_spans_parent_child():
    client, sent = make_client()
    with client.trace("t") as trace:
        with trace.span("agent", "agent_decision") as outer:
            with trace.span("llm_invocation") as inner:
                with tracelens.span("deep", "custom") as deepest:  # module-level helper
                    pass
            with outer.span("tool_selection") as sibling:
                pass
        with trace.span("final_generation") as top:
            pass
    spans = spans_by_name(sent[0])
    assert spans["agent"]["parent_span_id"] is None
    assert spans["llm_invocation"]["parent_span_id"] == str(outer.id)
    assert spans["deep"]["parent_span_id"] == str(inner.id)
    assert spans["tool_selection"]["parent_span_id"] == str(outer.id)
    assert spans["final_generation"]["parent_span_id"] is None
    assert [s["sequence"] for s in sent[0]["spans"]] == sorted(s["sequence"] for s in sent[0]["spans"])
    assert deepest.parent is inner and sibling.parent is outer and top.parent is None


def test_context_is_restored_after_span():
    client, _ = make_client()
    with client.trace("t") as trace:
        assert tracelens.current_trace() is trace
        with trace.span("a") as a:
            assert tracelens.current_span() is a
        assert tracelens.current_span() is None
    assert tracelens.current_trace() is None


def test_execution_duration_measured():
    client, sent = make_client()
    with client.trace("t") as trace:
        with trace.span("slow") as span:
            time.sleep(0.05)
    assert span.duration_ms is not None and span.duration_ms >= 45
    s = sent[0]["spans"][0]
    from datetime import datetime

    start = datetime.fromisoformat(s["start_time"])
    end = datetime.fromisoformat(s["end_time"])
    assert (end - start).total_seconds() >= 0.045


def test_exception_captured_and_reraised():
    client, sent = make_client()
    with pytest.raises(ZeroDivisionError):
        with client.trace("t") as trace:
            with trace.span("outer") as outer:
                with trace.span("tool_execution") as tool:
                    1 / 0  # noqa: B018
    spans = spans_by_name(sent[0])
    assert spans["tool_execution"]["status"] == "error"
    err = spans["tool_execution"]["error"]
    assert err["type"] == "ZeroDivisionError"
    assert "division by zero" in err["message"]
    assert "Traceback" in err["stacktrace"]
    # the parent saw the same exception propagate and points at its origin
    assert spans["outer"]["status"] == "error"
    assert spans["outer"]["error"]["attributes"]["origin_span_id"] == str(tool.id)
    assert sent[0]["trace"]["status"] == "error"
    assert any(e["name"] == "exception" for e in spans["tool_execution"]["events"])
    assert outer.status == "error"


def test_handled_exception_and_manual_error():
    client, sent = make_client()
    with client.trace("t") as trace:
        with trace.span("tool_execution") as span:
            try:
                raise KeyError("order")
            except KeyError as exc:
                span.record_exception(exc)
        with trace.span("validate") as v:
            v.set_error("schema mismatch", type="ValidationError", field="x")
    spans = spans_by_name(sent[0])
    assert spans["tool_execution"]["status"] == "error"
    assert spans["validate"]["error"]["type"] == "ValidationError"
    assert sent[0]["trace"]["status"] == "success"  # nothing escaped the trace


def test_interrupt_and_unclosed_spans():
    client, sent = make_client()
    with pytest.raises(KeyboardInterrupt):
        with client.trace("t") as trace:
            with trace.span("llm_invocation"):
                raise KeyboardInterrupt
    assert sent[0]["spans"][0]["status"] == "interrupted"
    assert sent[0]["trace"]["status"] == "interrupted"

    client, sent = make_client()
    with client.trace("t2") as trace:
        trace.span("forgotten").start()
    s = sent[0]["spans"][0]
    assert s["status"] == "interrupted" and s["error"]["type"] == "SpanNotClosed"


def test_llm_tool_retrieval_recording():
    client, sent = make_client()
    with client.trace("t") as trace:
        with trace.span("llm_invocation") as llm:
            llm.record_llm(
                model="gpt-x", provider="openai", system_prompt="sys", user_prompt="hi",
                parameters={"temperature": 0},
                tool_calls=[{"id": "1", "type": "function",
                             "function": {"name": "lookup", "arguments": '{"id": 3}'}}],
                token_usage={"input_tokens": 3},
            )
        with trace.span("lookup", "tool_execution") as tool:
            tool.record_tool("lookup", arguments={"id": 3}, result={"ok": True})
        with trace.span("kb", "retrieval") as ret:
            ret.record_retrieval("q", [{"id": "a", "content": "A", "score": 0.9}, {"content": "B"}], top_k=2)
            ret.mark_documents_used(["a"])
    spans = spans_by_name(sent[0])
    call = spans["llm_invocation"]["llm"]["tool_calls"][0]
    assert call == {"id": "1", "name": "lookup", "raw_arguments": '{"id": 3}', "arguments": {"id": 3}}
    assert spans["lookup"]["tool"]["result"] == {"ok": True}
    docs = spans["kb"]["retrieval"]["documents"]
    assert [d["document_id"] for d in docs] == ["a", "doc-1"]
    assert docs[0]["used_in_context"] is True and docs[1]["used_in_context"] is False


def test_live_mode_sends_start_and_end():
    client, sent = make_client(mode="live")
    with client.trace("t") as trace:
        with trace.span("step"):
            pass
    statuses = [(p["trace"]["status"], [s["status"] for s in p["spans"]]) for p in sent]
    assert statuses[0] == ("running", [])
    assert ("running", ["running"]) in statuses
    assert ("running", ["success"]) in statuses
    assert statuses[-1] == ("success", ["success"])
    merged = merge_payloads(sent)
    assert len(merged) == 1 and merged[0]["spans"][0]["status"] == "success"
    assert merged[0]["trace"]["status"] == "success"


def test_background_export_and_failures_do_not_raise():
    sent = []
    client = TraceLens(transport=sent.append, background=True)
    for i in range(5):
        with client.trace(f"t{i}") as trace:
            with trace.span("x"):
                pass
    assert client.flush(5)
    assert len(sent) == 5

    def broken(_payload):
        raise ConnectionError("backend down")

    failing = TraceLens(transport=broken, background=False)
    failing.exporter.retry_backoff = 0
    with failing.trace("t") as trace:
        with trace.span("x"):
            pass
    assert failing.exporter.failed_payloads == 1


def test_context_propagates_to_threads_and_tasks():
    client, sent = make_client()
    with client.trace("t") as trace:
        with trace.span("parent") as parent:
            def work():
                with tracelens.span("in_thread"):
                    pass

            ctx = contextvars.copy_context()
            t = threading.Thread(target=ctx.run, args=(work,))
            t.start()
            t.join()

            async def task(name):
                with tracelens.span(name):
                    await asyncio.sleep(0.001)

            async def main():
                await asyncio.gather(task("task_a"), task("task_b"))

            asyncio.run(main())
    spans = spans_by_name(sent[0])
    for name in ("in_thread", "task_a", "task_b"):
        assert spans[name]["parent_span_id"] == str(parent.id)


def test_observe_decorator():
    client, sent = make_client()

    @client.observe(span_type="tool_execution")
    def add(a, b):
        return a + b

    @tracelens.observe()
    async def shout(text):
        return text.upper()

    assert add(1, 2) == 3  # no active trace -> the client starts one
    assert sent[-1]["trace"]["name"] == "add"
    assert sent[-1]["spans"][0]["input"] == {"a": 1, "b": 2}
    assert sent[-1]["spans"][0]["output"] == 3

    with client.trace("t"):
        add(2, 3)
        assert asyncio.run(shout("x")) == "X"
    names = [s["name"] for s in sent[-1]["spans"]]
    assert names == ["add", "shout"]
    # outside a trace the module-level decorator is a no-op
    assert asyncio.run(shout("y")) == "Y"
    assert isinstance(tracelens.span("x"), tracelens.NoOpSpan)


def test_w3c_propagation_roundtrip():
    client, sent = make_client()
    with client.trace("upstream") as up:
        with up.span("call_service") as call:
            headers: dict[str, str] = {}
            tracelens.inject(headers, up.id, call.id)
    assert headers["traceparent"] == f"00-{up.id.hex}-{call.id.hex[:16]}-01"
    with client.trace("downstream", headers=headers) as down:
        with down.span("handle"):
            pass
    assert down.id == up.id
    assert sent[-1]["spans"][0]["parent_span_id"] == str(call.id)
    assert tracelens.extract({"traceparent": "garbage"}) is None


def test_disabled_client_exports_nothing():
    client, sent = make_client(enabled=False)
    with client.trace("t") as trace:
        with trace.span("x"):
            pass
    assert sent == [] and trace.status == "success"


def test_serialization_of_unusual_values():
    client, sent = make_client(max_string_length=10)

    class Obj:
        def __init__(self):
            self.value = 1
            self._private = 2

    circular: dict = {}
    circular["self"] = circular
    with client.trace("t") as trace:
        with trace.span("x") as s:
            s.set_input({"obj": Obj(), "long": "a" * 50, "circ": circular, "bytes": b"123", "set": {1}})
    data = sent[0]["spans"][0]["input"]
    assert data["obj"] == {"__type__": "Obj", "value": 1}
    assert data["long"].startswith("aaaaaaaaaa…")
    assert data["circ"]["self"] == "<circular reference>"
    assert data["bytes"] == "<3 bytes>" and data["set"] == [1]
