"""OpenTelemetry bridge.

``TraceLensSpanExporter`` is an OpenTelemetry SDK ``SpanExporter``: applications that
are already instrumented with OpenTelemetry (including GenAI semantic conventions,
``gen_ai.*`` attributes) can send their spans to TraceLens without code changes:

    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from tracelens.otel import TraceLensSpanExporter

    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(TraceLensSpanExporter(endpoint="http://localhost:8000")))

Requires ``opentelemetry-sdk``.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import StatusCode

from tracelens.exporter import CallableTransport, HttpTransport, Transport

_MASK64 = (1 << 64) - 1

_GENAI_OPERATION_TYPES = {
    "chat": "llm_invocation",
    "text_completion": "llm_invocation",
    "generate_content": "llm_invocation",
    "embeddings": "embedding",
    "execute_tool": "tool_execution",
    "invoke_agent": "agent_decision",
    "create_agent": "custom",
}


def span_uuid(trace_id: int, span_id: int) -> uuid.UUID:
    """Deterministic UUID for an OTel span (64-bit span id + low half of the trace id)."""
    return uuid.UUID(int=((span_id & _MASK64) << 64) | (trace_id & _MASK64))


def _ts(ns: int | None) -> str | None:
    if ns is None:
        return None
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat()


def _maybe_json(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def convert_span(span: ReadableSpan) -> dict[str, Any]:
    ctx = span.context
    attrs = {k: (list(v) if isinstance(v, tuple) else v) for k, v in (span.attributes or {}).items()}
    span_type = attrs.pop("tracelens.span_type", None)
    operation = attrs.get("gen_ai.operation.name")
    if span_type is None:
        span_type = _GENAI_OPERATION_TYPES.get(str(operation), None)
    if span_type is None and "gen_ai.tool.name" in attrs:
        span_type = "tool_execution"
    if span_type is None and (attrs.get("db.system") in {"chroma", "pinecone", "qdrant", "weaviate", "milvus", "pgvector"}):
        span_type = "retrieval"
    payload: dict[str, Any] = {
        "id": str(span_uuid(ctx.trace_id, ctx.span_id)),
        "parent_span_id": str(span_uuid(ctx.trace_id, span.parent.span_id)) if span.parent else None,
        "name": span.name,
        "span_type": span_type or "custom",
        "start_time": _ts(span.start_time),
        "end_time": _ts(span.end_time),
        "metadata": {**attrs, "otel.span_id": format(ctx.span_id, "016x"), "otel.kind": span.kind.name},
    }
    if "tracelens.input" in attrs:
        payload["input"] = _maybe_json(attrs.pop("tracelens.input"))
    if "tracelens.output" in attrs:
        payload["output"] = _maybe_json(attrs.pop("tracelens.output"))

    status = span.status.status_code
    payload["status"] = "error" if status == StatusCode.ERROR else ("success" if span.end_time else "running")
    events = []
    for event in span.events:
        event_attrs = dict(event.attributes or {})
        events.append({"name": event.name, "timestamp": _ts(event.timestamp), "attributes": event_attrs or None})
        if event.name == "exception":
            payload["error"] = {
                "type": event_attrs.get("exception.type"),
                "message": event_attrs.get("exception.message"),
                "stacktrace": event_attrs.get("exception.stacktrace"),
            }
    if status == StatusCode.ERROR and "error" not in payload:
        payload["error"] = {"type": "Error", "message": span.status.description}
    if events:
        payload["events"] = events

    if payload["span_type"] in ("llm_invocation", "embedding"):
        usage = {
            k.removeprefix("gen_ai.usage."): v for k, v in attrs.items() if k.startswith("gen_ai.usage.")
        }
        params = {
            k.removeprefix("gen_ai.request."): v
            for k, v in attrs.items()
            if k.startswith("gen_ai.request.") and k != "gen_ai.request.model"
        }
        payload["llm"] = {
            k: v
            for k, v in {
                "model": attrs.get("gen_ai.response.model") or attrs.get("gen_ai.request.model"),
                "provider": attrs.get("gen_ai.provider.name") or attrs.get("gen_ai.system"),
                "parameters": params or None,
                "token_usage": usage or None,
                "system_prompt": attrs.get("gen_ai.system_instructions"),
                "messages": _maybe_json(attrs.get("gen_ai.input.messages")),
                "raw_response": _maybe_json(attrs.get("gen_ai.output.messages")),
            }.items()
            if v is not None
        }
    if payload["span_type"] == "tool_execution":
        payload["tool"] = {
            "name": attrs.get("gen_ai.tool.name") or span.name,
            "arguments": _maybe_json(attrs.get("gen_ai.tool.call.arguments")),
            "result": _maybe_json(attrs.get("gen_ai.tool.call.result")),
            "tool_call_id": attrs.get("gen_ai.tool.call.id"),
        }
    return payload


class TraceLensSpanExporter(SpanExporter):
    def __init__(
        self,
        endpoint: str = "http://localhost:8000",
        application: str = "default",
        transport: Transport | None = None,
    ) -> None:
        self.application = application
        self.transport: Transport = transport or HttpTransport(endpoint)

    @classmethod
    def with_callable(cls, fn, application: str = "default") -> TraceLensSpanExporter:  # noqa: ANN001
        return cls(application=application, transport=CallableTransport(fn))

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        grouped: dict[int, list[ReadableSpan]] = defaultdict(list)
        for span in spans:
            grouped[span.context.trace_id].append(span)
        try:
            for trace_id, group in grouped.items():
                roots = [s for s in group if s.parent is None]
                header: dict[str, Any] = {"id": str(uuid.UUID(int=trace_id)), "application": self.application}
                if roots:
                    root = roots[0]
                    header["name"] = root.name
                    header["end_time"] = _ts(root.end_time)
                    header["status"] = "error" if root.status.status_code == StatusCode.ERROR else "success"
                self.transport.send({"trace": header, "spans": [convert_span(s) for s in group]})
        except Exception:  # noqa: BLE001
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        close = getattr(self.transport, "close", None)
        if callable(close):
            close()
