"""ORM -> response schema conversion."""

from __future__ import annotations

from app.models import RetrievalDocument, Span, SpanEvent, Trace
from app.schemas.read import (
    RetrievalDocumentRead,
    SpanEventRead,
    SpanRead,
    TraceDetail,
    TraceSummary,
)


def trace_summary(trace: Trace) -> TraceSummary:
    attrs = trace.attributes or {}
    return TraceSummary(
        id=trace.id,
        name=trace.name,
        application=trace.application.name,
        status=trace.status,
        start_time=trace.start_time,
        end_time=trace.end_time,
        duration_ms=trace.duration_ms,
        span_count=trace.span_count,
        error_count=trace.error_count,
        tags=trace.tags,
        execution_mode=attrs.get("execution_mode"),
    )


def trace_detail(trace: Trace) -> TraceDetail:
    return TraceDetail(
        **trace_summary(trace).model_dump(),
        input=trace.input,
        output=trace.output,
        metadata=trace.attributes,
    )


def event_read(event: SpanEvent) -> SpanEventRead:
    return SpanEventRead(
        id=event.id,
        span_id=event.span_id,
        trace_id=event.trace_id,
        name=event.name,
        timestamp=event.timestamp,
        attributes=event.attributes,
    )


def document_read(doc: RetrievalDocument) -> RetrievalDocumentRead:
    return RetrievalDocumentRead(
        id=doc.id,
        document_id=doc.document_id,
        rank=doc.rank,
        score=doc.score,
        content=doc.content,
        metadata=doc.attributes,
        used_in_context=doc.used_in_context,
    )


def span_read(span: Span) -> SpanRead:
    return SpanRead(
        id=span.id,
        trace_id=span.trace_id,
        parent_span_id=span.parent_span_id,
        sequence=span.sequence,
        name=span.name,
        span_type=span.span_type,
        status=span.status,
        start_time=span.start_time,
        end_time=span.end_time,
        duration_ms=span.duration_ms,
        input=span.input,
        output=span.output,
        metadata=span.attributes,
        error=span.error,
        llm=span.llm,
        tool=span.tool,
        retrieval=span.retrieval,
        events=[event_read(e) for e in span.events],
        documents=[document_read(d) for d in span.documents],
    )
