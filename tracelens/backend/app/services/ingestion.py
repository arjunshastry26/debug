"""Trace ingestion with upsert semantics.

The same endpoint serves two SDK modes:

* batch: the whole trace is sent once, after it finishes;
* live: each span is sent when it starts and again when it ends, so the debugger can
  show running operations as they happen.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Application, RetrievalDocument, Span, SpanEvent, Trace
from app.schemas.ingest import IngestRequest, SpanIn

FINAL_STATUSES = {"success", "error", "interrupted"}


class IngestionConflict(Exception):
    """Raised when a request would move a span into a different trace."""


def _duration_ms(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() * 1000.0, 3)


def _merge_dict(current: dict | None, update: dict | None) -> dict | None:
    if update is None:
        return current
    merged = dict(current or {})
    merged.update(update)
    return merged


def get_or_create_application(db: Session, name: str) -> Application:
    app = db.scalar(select(Application).where(Application.name == name))
    if app is None:
        app = Application(name=name)
        db.add(app)
        db.flush()
    return app


def _apply_span(db: Session, span: Span, data: SpanIn, is_new: bool) -> None:
    provided = data.model_fields_set
    span.name = data.name
    span.span_type = data.span_type
    span.status = data.status or span.status
    span.start_time = data.start_time
    if "parent_span_id" in provided or is_new:
        span.parent_span_id = data.parent_span_id
    if "end_time" in provided or is_new:
        span.end_time = data.end_time
    span.duration_ms = _duration_ms(span.start_time, span.end_time)
    for attr in ("input", "output"):
        if attr in provided or is_new:
            setattr(span, attr, getattr(data, attr))
    if data.metadata is not None:
        span.attributes = _merge_dict(span.attributes, data.metadata)
    if "error" in provided or is_new:
        span.error = data.error.model_dump(exclude_none=True) if data.error else None
    if data.llm is not None:
        span.llm = data.llm.model_dump(exclude_none=True)
    if data.tool is not None:
        span.tool = data.tool.model_dump(exclude_none=True)
    if data.retrieval is not None:
        span.retrieval = data.retrieval.model_dump(exclude_none=True, exclude={"documents"})

    if data.events:
        existing_ids = {e.id for e in span.events} if not is_new else set()
        for event in data.events:
            event_id = event.id or uuid.uuid4()
            if event_id in existing_ids:
                continue
            span.events.append(
                SpanEvent(
                    id=event_id,
                    trace_id=span.trace_id,
                    name=event.name,
                    timestamp=event.timestamp,
                    attributes=event.attributes,
                )
            )

    if data.retrieval is not None and data.retrieval.documents is not None:
        if not is_new:
            span.documents.clear()
            db.flush()
        for index, doc in enumerate(data.retrieval.documents):
            span.documents.append(
                RetrievalDocument(
                    trace_id=span.trace_id,
                    document_id=doc.document_id,
                    rank=doc.rank if doc.rank is not None else index,
                    score=doc.score,
                    content=doc.content,
                    attributes=doc.metadata,
                    used_in_context=doc.used_in_context,
                )
            )


def ingest(db: Session, request: IngestRequest) -> tuple[Trace, list[Span]]:
    """Upsert a trace and its spans. Returns the trace and the spans touched."""
    header = request.trace
    trace_id = header.id or uuid.uuid4()
    application = get_or_create_application(db, header.application)

    span_starts = [s.start_time for s in request.spans]
    trace = db.get(Trace, trace_id)
    is_new_trace = trace is None
    if trace is None:
        start = header.start_time or (min(span_starts) if span_starts else None)
        root_names = [s.name for s in request.spans if s.parent_span_id is None]
        trace = Trace(
            id=trace_id,
            application_id=application.id,
            name=header.name or (root_names[0] if root_names else "unnamed trace"),
            status="running",
            start_time=start or datetime.now(timezone.utc),
        )
        db.add(trace)
        db.flush()
    else:
        if "application" in header.model_fields_set:
            trace.application_id = application.id
        if header.name:
            trace.name = header.name

    provided = header.model_fields_set
    if header.start_time is not None:
        trace.start_time = header.start_time
    if header.end_time is not None:
        trace.end_time = header.end_time
    if "input" in provided:
        trace.input = header.input
    if "output" in provided:
        trace.output = header.output
    if header.metadata is not None:
        trace.attributes = _merge_dict(trace.attributes, header.metadata)
    if header.tags is not None:
        trace.tags = sorted(set(trace.tags or []) | set(header.tags))

    # --- spans --------------------------------------------------------------
    ids = [s.id for s in request.spans]
    existing: dict[uuid.UUID, Span] = {}
    if ids:
        for span in db.scalars(select(Span).where(Span.id.in_(ids))):
            if span.trace_id != trace_id:
                raise IngestionConflict(
                    f"span {span.id} already belongs to trace {span.trace_id}"
                )
            existing[span.id] = span

    next_sequence = (
        db.scalar(select(func.max(Span.sequence)).where(Span.trace_id == trace_id)) or 0
    )
    if not is_new_trace or existing:
        next_sequence += 1
    touched: list[Span] = []
    for data in sorted(request.spans, key=lambda s: (s.start_time, s.sequence or 0)):
        span = existing.get(data.id)
        is_new = span is None
        if span is None:
            sequence = data.sequence if data.sequence is not None else next_sequence
            next_sequence = max(next_sequence, sequence) + 1
            span = Span(id=data.id, trace_id=trace_id, sequence=sequence, status="running")
            db.add(span)
        elif data.sequence is not None:
            span.sequence = data.sequence
        _apply_span(db, span, data, is_new)
        touched.append(span)
    db.flush()

    # --- aggregates ---------------------------------------------------------
    rows = db.execute(
        select(Span.status, Span.parent_span_id, Span.start_time, Span.end_time).where(
            Span.trace_id == trace_id
        )
    ).all()
    trace.span_count = len(rows)
    trace.error_count = sum(1 for r in rows if r.status == "error")
    if rows:
        earliest = min(r.start_time for r in rows)
        if earliest < trace.start_time:
            trace.start_time = earliest

    if header.status is not None:
        trace.status = header.status
    elif is_new_trace or trace.status == "running":
        if any(r.status == "running" for r in rows):
            trace.status = "running"
        elif rows:
            root_error = any(r.status == "error" and r.parent_span_id is None for r in rows)
            trace.status = "error" if root_error else "success"

    if trace.status in FINAL_STATUSES and trace.end_time is None and rows:
        ends = [r.end_time for r in rows if r.end_time is not None]
        if ends:
            trace.end_time = max(ends)
    trace.duration_ms = _duration_ms(trace.start_time, trace.end_time)

    db.commit()
    return trace, touched
