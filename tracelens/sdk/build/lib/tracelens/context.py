"""Context propagation built on the OpenTelemetry context API.

The active TraceLens trace and span are stored in the OpenTelemetry ``Context`` so they
follow the same rules as OTel spans: they propagate through ``contextvars`` into
asyncio tasks and into threads started with ``contextvars.copy_context()``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from opentelemetry import context as otel_context

if TYPE_CHECKING:
    from tracelens.span import Span, Trace

_SPAN_KEY = otel_context.create_key("tracelens.current_span")
_TRACE_KEY = otel_context.create_key("tracelens.current_trace")


def current_span() -> Span | None:
    return otel_context.get_value(_SPAN_KEY)  # type: ignore[return-value]


def current_trace() -> Trace | None:
    return otel_context.get_value(_TRACE_KEY)  # type: ignore[return-value]


def activate(trace: Trace, span: Span | None) -> Any:
    """Make ``trace``/``span`` current. Returns a token for :func:`deactivate`."""
    ctx = otel_context.set_value(_TRACE_KEY, trace)
    ctx = otel_context.set_value(_SPAN_KEY, span, ctx)
    return otel_context.attach(ctx)


def deactivate(token: Any) -> None:
    otel_context.detach(token)


def set_current(trace: Trace | None, span: Span | None) -> None:
    """Set the current trace/span without a token (used by callback-based adapters
    whose start and end hooks cannot share a token safely)."""
    ctx = otel_context.set_value(_TRACE_KEY, trace)
    ctx = otel_context.set_value(_SPAN_KEY, span, ctx)
    otel_context.attach(ctx)
