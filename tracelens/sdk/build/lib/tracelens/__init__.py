"""TraceLens SDK: record observable execution traces of LLM applications.

    from tracelens import TraceLens

    client = TraceLens(endpoint="http://localhost:8000")
    with client.trace("customer_query") as trace:
        with trace.span("prompt_construction") as span:
            span.set_output(build_prompt())
"""

from tracelens.client import TraceLens, current_span, current_trace, observe, span
from tracelens.propagation import extract, format_traceparent, inject
from tracelens.span import NoOpSpan, Span, Trace
from tracelens.types import SpanType, Status

__all__ = [
    "TraceLens",
    "Trace",
    "Span",
    "NoOpSpan",
    "SpanType",
    "Status",
    "span",
    "observe",
    "current_span",
    "current_trace",
    "inject",
    "extract",
    "format_traceparent",
]
__version__ = "0.1.0"
