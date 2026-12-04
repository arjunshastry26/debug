"""The TraceLens client: entry point of the SDK."""

from __future__ import annotations

import atexit
import functools
import inspect
import os
import uuid
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal, TypeVar

from tracelens import context as ctx
from tracelens.exporter import CallableTransport, Exporter, HttpTransport, Transport
from tracelens.propagation import extract
from tracelens.span import _UNSET, NoOpSpan, Span, Trace

F = TypeVar("F", bound=Callable[..., Any])
Mode = Literal["batch", "live"]


class TraceLens:
    """Create traces and spans and ship them to a TraceLens backend.

    Parameters
    ----------
    endpoint:
        Base URL of the TraceLens API (``TRACELENS_ENDPOINT`` env var by default).
    application:
        Application name traces are grouped under.
    mode:
        ``"batch"`` sends each trace once when it ends. ``"live"`` sends every span
        when it starts and when it ends so the debugger can stream the execution.
    background:
        Export from a background thread (default). ``False`` sends synchronously.
    transport:
        Custom transport (object with ``send(payload)`` or a callable); overrides
        ``endpoint``. Useful for tests.
    enabled:
        When ``False`` nothing is exported (spans are still recorded in memory).
    """

    def __init__(
        self,
        endpoint: str | None = None,
        *,
        application: str | None = None,
        mode: Mode | None = None,
        background: bool = True,
        transport: Transport | Callable[[dict[str, Any]], Any] | None = None,
        enabled: bool | None = None,
        timeout: float = 5.0,
        max_string_length: int = 50_000,
        default_metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.endpoint = endpoint or os.getenv("TRACELENS_ENDPOINT", "http://localhost:8000")
        self.application = application or os.getenv("TRACELENS_APPLICATION", "default")
        self.mode: Mode = mode or os.getenv("TRACELENS_MODE", "batch")  # type: ignore[assignment]
        if self.mode not in ("batch", "live"):
            raise ValueError("mode must be 'batch' or 'live'")
        if enabled is None:
            enabled = os.getenv("TRACELENS_ENABLED", "true").lower() not in ("0", "false", "no")
        self.enabled = enabled
        self.max_string_length = max_string_length
        self.default_metadata = dict(default_metadata or {})
        if transport is None:
            resolved: Transport = HttpTransport(self.endpoint, timeout=timeout)
        elif callable(transport) and not hasattr(transport, "send"):
            resolved = CallableTransport(transport)
        else:
            resolved = transport  # type: ignore[assignment]
        self.exporter = Exporter(resolved, background=background)
        self.finished_traces: list[Trace] = []
        self._keep_finished = 100
        atexit.register(self.shutdown)

    # ------------------------------------------------------------------ public API
    def trace(
        self,
        name: str,
        *,
        input: Any = _UNSET,
        metadata: Mapping[str, Any] | None = None,
        tags: Iterable[str] | None = None,
        trace_id: uuid.UUID | str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Trace:
        """Start a trace (use as a context manager).

        ``headers`` may carry a W3C ``traceparent`` from an upstream service; the new
        spans then join that trace under the remote parent span.
        """
        parent_span_id = None
        if headers:
            extracted = extract(headers)
            if extracted:
                trace_id, parent_span_id = extracted
        if isinstance(trace_id, str):
            trace_id = uuid.UUID(trace_id)
        merged = {**self.default_metadata, **(metadata or {})}
        return Trace(
            self, name, input=input, metadata=merged or None, tags=tags,
            trace_id=trace_id, parent_span_id=parent_span_id,
        )

    def span(self, name: str, span_type: str | None = None, **kwargs: Any) -> Span | NoOpSpan:
        """Create a span in the current trace (no-op if no trace is active)."""
        return span(name, span_type, **kwargs)

    def observe(
        self,
        name: str | None = None,
        span_type: str | None = None,
        *,
        capture_input: bool = True,
        capture_output: bool = True,
    ) -> Callable[[F], F]:
        """Decorator recording a function call as a span. Starts a new trace when
        called outside of any trace."""
        return _observe(self, name, span_type, capture_input, capture_output)

    def flush(self, timeout: float = 10.0) -> bool:
        return self.exporter.flush(timeout)

    def shutdown(self, timeout: float = 10.0) -> None:
        self.exporter.shutdown(timeout)

    # ------------------------------------------------------------------ hooks
    def _submit(self, payload: dict[str, Any]) -> None:
        if self.enabled:
            self.exporter.submit(payload)

    def _on_trace_start(self, trace: Trace) -> None:
        if self.mode == "live":
            self._submit({"trace": trace.header_payload(), "spans": []})

    def _on_span_change(self, trace: Trace, span: Span, update: bool = False) -> None:
        if self.mode == "live":
            self._submit({"trace": trace.header_payload(), "spans": [span.to_payload()]})

    def _on_trace_end(self, trace: Trace) -> None:
        self._submit(trace.to_payload())
        self.finished_traces.append(trace)
        del self.finished_traces[: -self._keep_finished]


# ---------------------------------------------------------------------- module API


def current_span() -> Span | None:
    return ctx.current_span()


def current_trace() -> Trace | None:
    return ctx.current_trace()


def span(
    name: str,
    span_type: str | None = None,
    *,
    input: Any = _UNSET,
    metadata: Mapping[str, Any] | None = None,
) -> Span | NoOpSpan:
    """Create a child of the current span in the current trace.

    Returns a no-op span when called outside a trace, so library code can be
    instrumented unconditionally.
    """
    trace = ctx.current_trace()
    if trace is None:
        return NoOpSpan()
    return trace.span(name, span_type, input=input, metadata=metadata)


def observe(
    name: str | None = None,
    span_type: str | None = None,
    *,
    capture_input: bool = True,
    capture_output: bool = True,
) -> Callable[[F], F]:
    """Decorator recording a call as a span of the current trace (no-op outside one)."""
    return _observe(None, name, span_type, capture_input, capture_output)


def _call_args(fn: Callable[..., Any], args: tuple, kwargs: dict) -> dict[str, Any]:
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs)
        return {k: v for k, v in bound.arguments.items() if k not in ("self", "cls")}
    except (TypeError, ValueError):
        return {"args": list(args), "kwargs": kwargs}


def _observe(
    client: TraceLens | None,
    name: str | None,
    span_type: str | None,
    capture_input: bool,
    capture_output: bool,
) -> Callable[[F], F]:
    def decorator(fn: F) -> F:
        span_name = name or fn.__name__

        def _open(args: tuple, kwargs: dict) -> tuple[Any, Any]:
            trace = ctx.current_trace()
            owned_trace = None
            if trace is None:
                if client is None:
                    return None, None
                owned_trace = client.trace(span_name)
                trace = owned_trace
            span_obj = trace.span(span_name, span_type)
            if capture_input:
                span_obj.set_input(_call_args(fn, args, kwargs))
            return owned_trace, span_obj

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                owned, span_obj = _open(args, kwargs)
                if span_obj is None:
                    return await fn(*args, **kwargs)
                if owned is not None:
                    owned.__enter__()
                try:
                    with span_obj:
                        result = await fn(*args, **kwargs)
                        if capture_output:
                            span_obj.set_output(result)
                        return result
                finally:
                    if owned is not None:
                        import sys

                        owned.__exit__(*sys.exc_info())

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            owned, span_obj = _open(args, kwargs)
            if span_obj is None:
                return fn(*args, **kwargs)
            if owned is not None:
                owned.__enter__()
            try:
                with span_obj:
                    result = fn(*args, **kwargs)
                    if capture_output:
                        span_obj.set_output(result)
                    return result
            finally:
                if owned is not None:
                    import sys

                    owned.__exit__(*sys.exc_info())

        return wrapper  # type: ignore[return-value]

    return decorator
