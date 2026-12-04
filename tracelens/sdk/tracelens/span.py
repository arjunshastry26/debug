"""Trace and Span objects."""

from __future__ import annotations

import asyncio
import threading
import traceback
import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from tracelens import context as ctx
from tracelens.serialize import to_jsonable
from tracelens.types import SpanType, Status, infer_span_type

if TYPE_CHECKING:
    from tracelens.client import TraceLens

_UNSET: Any = object()
_INTERRUPT_EXCEPTIONS: tuple[type[BaseException], ...] = (
    KeyboardInterrupt,
    GeneratorExit,
    asyncio.CancelledError,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def error_info(exc: BaseException) -> dict[str, Any]:
    cls = type(exc)
    qualname = cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"
    info: dict[str, Any] = {
        "type": qualname,
        "message": str(exc),
        "stacktrace": "".join(traceback.format_exception(cls, exc, exc.__traceback__)),
    }
    origin = getattr(exc, "_tracelens_origin_span", None)
    if origin is not None:
        info["attributes"] = {"origin_span_id": origin}
    return info


class Span:
    """One recorded operation. Use as a context manager (``with trace.span(...)``)."""

    def __init__(
        self,
        trace: Trace,
        name: str,
        span_type: str | None = None,
        *,
        parent: Span | None = None,
        input: Any = _UNSET,
        metadata: Mapping[str, Any] | None = None,
        span_id: uuid.UUID | None = None,
    ) -> None:
        self.trace = trace
        self.id = span_id or uuid.uuid4()
        self.name = name
        self.span_type = infer_span_type(name, span_type)
        self.parent = parent
        self.parent_id: uuid.UUID | None = parent.id if parent is not None else None
        self.status: str = Status.RUNNING.value
        self.start_time: datetime | None = None
        self.end_time: datetime | None = None
        self.sequence: int | None = None
        self.input: Any = None
        self.output: Any = None
        self._has_input = False
        self._has_output = False
        self.metadata: dict[str, Any] = {}
        self.error: dict[str, Any] | None = None
        self.llm: dict[str, Any] | None = None
        self.tool: dict[str, Any] | None = None
        self.retrieval: dict[str, Any] | None = None
        self.events: list[dict[str, Any]] = []
        self._status_explicit = False
        self._token: Any = None
        self._lock = threading.Lock()
        if input is not _UNSET:
            self.set_input(input)
        if metadata:
            self.set_metadata(**metadata)

    # ---------------------------------------------------------------- lifecycle
    @property
    def started(self) -> bool:
        return self.start_time is not None

    @property
    def ended(self) -> bool:
        return self.end_time is not None

    @property
    def duration_ms(self) -> float | None:
        if self.start_time is None or self.end_time is None:
            return None
        return (self.end_time - self.start_time).total_seconds() * 1000

    def start(self) -> Span:
        if self.start_time is None:
            self.start_time = _now()
            self.sequence = self.trace._next_sequence()
            self.trace._on_span_start(self)
        return self

    def end(self, status: str | None = None, output: Any = _UNSET) -> None:
        with self._lock:
            if self.end_time is not None:
                return
            if output is not _UNSET:
                self.set_output(output)
            if status is not None:
                self.set_status(status)
            if not self._status_explicit or self.status == Status.RUNNING.value:
                if self.status == Status.RUNNING.value:
                    self.status = Status.SUCCESS.value
            if self.start_time is None:
                self.start()
            self.end_time = _now()
        self.trace._on_span_end(self)

    def __enter__(self) -> Span:
        self.start()
        self._token = ctx.activate(self.trace, self)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:  # noqa: ANN001
        if exc is not None:
            self._record_failure(exc)
        if self._token is not None:
            ctx.deactivate(self._token)
            self._token = None
        self.end()
        return False

    async def __aenter__(self) -> Span:
        return self.__enter__()

    async def __aexit__(self, exc_type, exc, tb) -> bool:  # noqa: ANN001
        return self.__exit__(exc_type, exc, tb)

    def _record_failure(self, exc: BaseException) -> None:
        interrupted = isinstance(exc, _INTERRUPT_EXCEPTIONS)
        self.record_exception(exc, status=Status.INTERRUPTED.value if interrupted else Status.ERROR.value)

    # ---------------------------------------------------------------- recording
    def _json(self, value: Any) -> Any:
        return to_jsonable(value, max_string=self.trace.client.max_string_length)

    def set_input(self, value: Any) -> Span:
        self.input = self._json(value)
        self._has_input = True
        return self

    def set_output(self, value: Any) -> Span:
        self.output = self._json(value)
        self._has_output = True
        return self

    def set_metadata(self, **values: Any) -> Span:
        self.metadata.update(self._json(values))
        return self

    set_attributes = set_metadata

    def set_status(self, status: str) -> Span:
        self.status = Status(status).value
        self._status_explicit = True
        return self

    def add_event(self, name: str, **attributes: Any) -> Span:
        self.events.append(
            {
                "id": str(uuid.uuid4()),
                "name": name,
                "timestamp": _now().isoformat(),
                "attributes": self._json(attributes) if attributes else None,
            }
        )
        self.trace._on_span_update(self)
        return self

    def record_exception(self, exc: BaseException, status: str = Status.ERROR.value) -> Span:
        """Record an exception on this span (also usable for handled exceptions)."""
        self.error = error_info(exc)
        self.set_status(status)
        self.add_event("exception", type=self.error["type"], message=self.error["message"])
        if getattr(exc, "_tracelens_origin_span", None) is None:
            try:
                exc._tracelens_origin_span = str(self.id)  # type: ignore[attr-defined]
            except (AttributeError, TypeError):
                pass
        return self

    def set_error(self, message: str, type: str = "Error", **attributes: Any) -> Span:
        """Record a failure that is not a Python exception (e.g. a validation failure)."""
        self.error = {"type": type, "message": message, "attributes": self._json(attributes) or None}
        self.set_status(Status.ERROR.value)
        return self

    def record_llm(
        self,
        *,
        model: str | None = None,
        provider: str | None = None,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
        context: Any = None,
        messages: list[Any] | None = None,
        parameters: Mapping[str, Any] | None = None,
        available_tools: list[Any] | None = None,
        tool_calls: Iterable[Mapping[str, Any]] | None = None,
        response_text: str | None = None,
        structured_output: Any = None,
        raw_response: Any = None,
        token_usage: Mapping[str, Any] | None = None,
        response_metadata: Mapping[str, Any] | None = None,
        output_schema: Mapping[str, Any] | None = None,
        is_mock: bool | None = None,
    ) -> Span:
        """Attach LLM invocation details. Can be called several times (fields merge)."""
        values = {
            "model": model,
            "provider": provider,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "context": context,
            "messages": messages,
            "parameters": dict(parameters) if parameters is not None else None,
            "available_tools": available_tools,
            "tool_calls": [normalize_tool_call(c) for c in tool_calls] if tool_calls is not None else None,
            "response_text": response_text,
            "structured_output": structured_output,
            "raw_response": raw_response,
            "token_usage": dict(token_usage) if token_usage is not None else None,
            "response_metadata": dict(response_metadata) if response_metadata is not None else None,
            "output_schema": dict(output_schema) if output_schema is not None else None,
            "is_mock": is_mock,
        }
        self.llm = {**(self.llm or {}), **{k: self._json(v) for k, v in values.items() if v is not None}}
        if self.span_type == SpanType.CUSTOM.value:
            self.span_type = SpanType.LLM_INVOCATION.value
        return self

    def record_tool(
        self,
        name: str,
        *,
        arguments: Any = None,
        result: Any = _UNSET,
        status: str | None = None,
        args_schema: Mapping[str, Any] | None = None,
        tool_call_id: str | None = None,
    ) -> Span:
        tool = dict(self.tool or {})
        tool["name"] = name
        if arguments is not None:
            tool["arguments"] = self._json(arguments)
        if result is not _UNSET:
            tool["result"] = self._json(result)
        if status is not None:
            tool["status"] = status
        if args_schema is not None:
            tool["args_schema"] = self._json(args_schema)
        if tool_call_id is not None:
            tool["tool_call_id"] = tool_call_id
        self.tool = tool
        if self.span_type == SpanType.CUSTOM.value:
            self.span_type = SpanType.TOOL_EXECUTION.value
        return self

    def record_retrieval(
        self,
        query: str | None = None,
        documents: Iterable[Any] | None = None,
        *,
        search_query: str | None = None,
        top_k: int | None = None,
        score_threshold: float | None = None,
        embedding_model: str | None = None,
        vector_store: str | None = None,
    ) -> Span:
        """Record a retrieval. ``documents`` may be dicts (document_id, content, score,
        metadata, used_in_context) or LangChain ``Document`` objects."""
        details = dict(self.retrieval or {})
        for key, value in {
            "query": query,
            "search_query": search_query,
            "top_k": top_k,
            "score_threshold": score_threshold,
            "embedding_model": embedding_model,
            "vector_store": vector_store,
        }.items():
            if value is not None:
                details[key] = value
        if documents is not None:
            details["documents"] = [
                normalize_document(doc, rank, self.trace.client.max_string_length)
                for rank, doc in enumerate(documents)
            ]
        self.retrieval = details
        if self.span_type == SpanType.CUSTOM.value:
            self.span_type = SpanType.RETRIEVAL.value
        return self

    def mark_documents_used(self, document_ids: Iterable[str]) -> Span:
        """Record which retrieved documents were actually placed in the model context."""
        used = set(document_ids)
        for doc in (self.retrieval or {}).get("documents", []):
            doc["used_in_context"] = doc["document_id"] in used
        self.trace._on_span_update(self)
        return self

    # ---------------------------------------------------------------- children
    def span(
        self, name: str, span_type: str | None = None, *, input: Any = _UNSET,
        metadata: Mapping[str, Any] | None = None,
    ) -> Span:
        return Span(self.trace, name, span_type, parent=self, input=input, metadata=metadata)

    def traceparent(self) -> str:
        from tracelens.propagation import format_traceparent

        return format_traceparent(self.trace.id, self.id)

    # ---------------------------------------------------------------- export
    def to_payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": str(self.id),
            "parent_span_id": str(self.parent_id) if self.parent_id else None,
            "name": self.name,
            "span_type": self.span_type,
            "status": self.status,
            "start_time": _iso(self.start_time),
            "end_time": _iso(self.end_time),
            "sequence": self.sequence,
        }
        if self._has_input:
            data["input"] = self.input
        if self._has_output:
            data["output"] = self.output
        if self.metadata:
            data["metadata"] = self.metadata
        if self.error is not None:
            data["error"] = self.error
        if self.llm is not None:
            data["llm"] = self.llm
        if self.tool is not None:
            data["tool"] = self.tool
        if self.retrieval is not None:
            data["retrieval"] = self.retrieval
        if self.events:
            data["events"] = list(self.events)
        return data

    def __repr__(self) -> str:
        return f"<Span {self.name} type={self.span_type} status={self.status} id={self.id}>"


def normalize_tool_call(call: Any) -> dict[str, Any]:
    """Accept LangChain/OpenAI style tool calls and normalise them."""
    import json

    if not isinstance(call, Mapping):
        call = to_jsonable(call)
    if "function" in call and isinstance(call["function"], Mapping):  # OpenAI wire format
        fn = call["function"]
        out: dict[str, Any] = {"id": call.get("id"), "name": fn.get("name")}
        raw = fn.get("arguments")
        if isinstance(raw, str):
            out["raw_arguments"] = raw
            try:
                out["arguments"] = json.loads(raw)
            except ValueError:
                out["arguments"] = None
        else:
            out["arguments"] = raw
        return {k: v for k, v in out.items() if v is not None or k == "arguments"}
    out = {"id": call.get("id"), "name": call.get("name") or "unknown", "arguments": call.get("args", call.get("arguments"))}
    if call.get("raw_arguments") is not None:
        out["raw_arguments"] = call["raw_arguments"]
    return {k: v for k, v in out.items() if v is not None or k == "arguments"}


def normalize_document(doc: Any, rank: int, max_string: int) -> dict[str, Any]:
    if isinstance(doc, Mapping):
        data = dict(doc)
        content = data.get("content", data.get("page_content", data.get("text")))
        metadata = data.get("metadata") or {}
        document_id = data.get("document_id") or data.get("id") or metadata.get("id") or f"doc-{rank}"
        score = data.get("score", metadata.get("score"))
        used = data.get("used_in_context")
        rank_value = data.get("rank", rank)
    else:  # LangChain Document-like
        content = getattr(doc, "page_content", None)
        metadata = dict(getattr(doc, "metadata", {}) or {})
        document_id = getattr(doc, "id", None) or metadata.get("id") or metadata.get("source") or f"doc-{rank}"
        score = metadata.get("score", metadata.get("relevance_score"))
        used = None
        rank_value = rank
    out = {
        "document_id": str(document_id),
        "rank": rank_value,
        "score": float(score) if isinstance(score, (int, float)) else None,
        "content": to_jsonable(content, max_string=max_string) if content is not None else None,
        "metadata": to_jsonable(metadata, max_string=max_string) or None,
    }
    if used is not None:
        out["used_in_context"] = bool(used)
    return out


class Trace:
    """A single request through an LLM application; the container of spans."""

    def __init__(
        self,
        client: TraceLens,
        name: str,
        *,
        input: Any = _UNSET,
        metadata: Mapping[str, Any] | None = None,
        tags: Iterable[str] | None = None,
        trace_id: uuid.UUID | None = None,
        parent_span_id: uuid.UUID | None = None,
    ) -> None:
        self.client = client
        self.id = trace_id or uuid.uuid4()
        self.name = name
        self.application = client.application
        self.status = Status.RUNNING.value
        self.start_time: datetime | None = None
        self.end_time: datetime | None = None
        self.input: Any = None
        self.output: Any = None
        self._has_input = False
        self._has_output = False
        self.metadata: dict[str, Any] = {}
        self.tags: list[str] = list(tags or [])
        # Remote parent (cross-process propagation): top-level spans attach to it.
        self.remote_parent_id = parent_span_id
        self.spans: dict[uuid.UUID, Span] = {}
        self._sequence = 0
        self._lock = threading.Lock()
        self._token: Any = None
        self._status_explicit = False
        if input is not _UNSET:
            self.set_input(input)
        if metadata:
            self.set_metadata(**metadata)

    # ---------------------------------------------------------------- lifecycle
    def _next_sequence(self) -> int:
        with self._lock:
            self._sequence += 1
            return self._sequence

    def start(self) -> Trace:
        if self.start_time is None:
            self.start_time = _now()
            self.client._on_trace_start(self)
        return self

    def end(self, status: str | None = None, output: Any = _UNSET) -> None:
        if self.end_time is not None:
            return
        if output is not _UNSET:
            self.set_output(output)
        if status is not None:
            self.set_status(status)
        if self.start_time is None:
            self.start()
        # Close spans the application forgot to end so they are not left "running".
        for span in list(self.spans.values()):
            if span.started and not span.ended:
                span.set_status(Status.INTERRUPTED.value)
                span.error = span.error or {
                    "type": "SpanNotClosed",
                    "message": "span was still open when its trace ended",
                }
                span.end()
        if self.status == Status.RUNNING.value:
            self.status = Status.SUCCESS.value
        self.end_time = _now()
        self.client._on_trace_end(self)

    def __enter__(self) -> Trace:
        self.start()
        self._token = ctx.activate(self, None)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:  # noqa: ANN001
        if exc is not None:
            interrupted = isinstance(exc, _INTERRUPT_EXCEPTIONS)
            self.set_status(Status.INTERRUPTED.value if interrupted else Status.ERROR.value)
            self.metadata["error"] = error_info(exc)
        if self._token is not None:
            ctx.deactivate(self._token)
            self._token = None
        self.end()
        return False

    async def __aenter__(self) -> Trace:
        return self.__enter__()

    async def __aexit__(self, exc_type, exc, tb) -> bool:  # noqa: ANN001
        return self.__exit__(exc_type, exc, tb)

    # ---------------------------------------------------------------- recording
    def set_input(self, value: Any) -> Trace:
        self.input = to_jsonable(value, max_string=self.client.max_string_length)
        self._has_input = True
        return self

    def set_output(self, value: Any) -> Trace:
        self.output = to_jsonable(value, max_string=self.client.max_string_length)
        self._has_output = True
        return self

    def set_metadata(self, **values: Any) -> Trace:
        self.metadata.update(to_jsonable(values))
        return self

    def set_status(self, status: str) -> Trace:
        self.status = Status(status).value
        self._status_explicit = True
        return self

    def span(
        self,
        name: str,
        span_type: str | None = None,
        *,
        input: Any = _UNSET,
        metadata: Mapping[str, Any] | None = None,
        parent: Span | None = None,
    ) -> Span:
        """Create a span. Its parent is ``parent``, else the current span of this
        trace (from context), else the trace's top level."""
        if parent is None:
            active = ctx.current_span()
            if active is not None and active.trace is self:
                parent = active
        span = Span(self, name, span_type, parent=parent, input=input, metadata=metadata)
        if parent is None and self.remote_parent_id is not None:
            span.parent_id = self.remote_parent_id
        return span

    def traceparent(self) -> str:
        from tracelens.propagation import format_traceparent

        active = ctx.current_span()
        return format_traceparent(self.id, active.id if active and active.trace is self else None)

    # ---------------------------------------------------------------- hooks
    def _on_span_start(self, span: Span) -> None:
        self.start()
        self.spans[span.id] = span
        self.client._on_span_change(self, span)

    def _on_span_update(self, span: Span) -> None:
        if span.started and not span.ended:
            self.client._on_span_change(self, span, update=True)

    def _on_span_end(self, span: Span) -> None:
        self.client._on_span_change(self, span)

    def header_payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": str(self.id),
            "name": self.name,
            "application": self.application,
            "status": self.status,
            "start_time": _iso(self.start_time),
            "end_time": _iso(self.end_time),
        }
        if self._has_input:
            data["input"] = self.input
        if self._has_output:
            data["output"] = self.output
        if self.metadata:
            data["metadata"] = self.metadata
        if self.tags:
            data["tags"] = self.tags
        return data

    def to_payload(self) -> dict[str, Any]:
        return {
            "trace": self.header_payload(),
            "spans": [s.to_payload() for s in self.spans.values() if s.started],
        }

    def __repr__(self) -> str:
        return f"<Trace {self.name} status={self.status} id={self.id}>"


class NoOpSpan:
    """Returned by module-level helpers when no trace is active."""

    def __getattr__(self, _name: str) -> Any:
        return lambda *args, **kwargs: self

    def __enter__(self) -> NoOpSpan:
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    async def __aenter__(self) -> NoOpSpan:
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False
