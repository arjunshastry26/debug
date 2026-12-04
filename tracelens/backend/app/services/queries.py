"""Read-side queries."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Select, String, cast, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import Application, Span, Trace
from app.schemas.read import SpanDetail, TraceEventRead
from app.services.serializers import span_read


def _trace_filters(
    stmt: Select,
    *,
    application: str | None,
    status: str | None,
    search: str | None,
    span_type: str | None,
    has_errors: bool | None,
    start_after: datetime | None,
    start_before: datetime | None,
    tag: str | None,
    execution_mode: str | None,
) -> Select:
    if application:
        stmt = stmt.where(Application.name == application)
    if status:
        stmt = stmt.where(Trace.status == status)
    if search:
        pattern = f"%{search.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Trace.name).like(pattern),
                func.lower(cast(Trace.id, String)).like(pattern),
                func.lower(Application.name).like(pattern),
            )
        )
    if span_type:
        stmt = stmt.where(
            exists().where(Span.trace_id == Trace.id, Span.span_type == span_type)
        )
    if has_errors is True:
        stmt = stmt.where(Trace.error_count > 0)
    elif has_errors is False:
        stmt = stmt.where(Trace.error_count == 0)
    if start_after:
        stmt = stmt.where(Trace.start_time >= start_after)
    if start_before:
        stmt = stmt.where(Trace.start_time <= start_before)
    if tag:
        # Portable tag match on the JSON-encoded array.
        stmt = stmt.where(cast(Trace.tags, String).like(f'%"{tag}"%'))
    if execution_mode:
        stmt = stmt.where(Trace.attributes["execution_mode"].as_string() == execution_mode)
    return stmt


def list_traces(
    db: Session,
    *,
    limit: int,
    offset: int,
    **filters,
) -> tuple[list[Trace], int]:
    base = select(Trace).join(Application)
    base = _trace_filters(base, **filters)
    total = db.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    rows = db.scalars(
        base.options(selectinload(Trace.application))
        .order_by(Trace.start_time.desc(), Trace.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def get_trace(db: Session, trace_id: uuid.UUID) -> Trace | None:
    return db.scalar(
        select(Trace).where(Trace.id == trace_id).options(selectinload(Trace.application))
    )


def span_query(trace_id: uuid.UUID) -> Select:
    return (
        select(Span)
        .where(Span.trace_id == trace_id)
        .options(selectinload(Span.events), selectinload(Span.documents))
        .order_by(Span.start_time, Span.sequence)
    )


def list_spans(
    db: Session,
    trace_id: uuid.UUID,
    *,
    span_type: str | None = None,
    status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[list[Span], int]:
    stmt = span_query(trace_id)
    if span_type:
        stmt = stmt.where(Span.span_type == span_type)
    if status:
        stmt = stmt.where(Span.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    if limit is not None:
        stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt).all()), total


def all_spans(db: Session, trace_id: uuid.UUID) -> list[Span]:
    return list(db.scalars(span_query(trace_id)).all())


def get_span_detail(db: Session, span_id: uuid.UUID) -> SpanDetail | None:
    span = db.scalar(
        select(Span)
        .where(Span.id == span_id)
        .options(selectinload(Span.events), selectinload(Span.documents))
    )
    if span is None:
        return None
    ordered = db.execute(
        select(Span.id, Span.parent_span_id)
        .where(Span.trace_id == span.trace_id)
        .order_by(Span.start_time, Span.sequence)
    ).all()
    ids = [row.id for row in ordered]
    position = ids.index(span.id)
    return SpanDetail(
        **span_read(span).model_dump(),
        children_ids=[row.id for row in ordered if row.parent_span_id == span.id],
        previous_span_id=ids[position - 1] if position > 0 else None,
        next_span_id=ids[position + 1] if position + 1 < len(ids) else None,
        position=position,
        total_spans=len(ids),
    )


def trace_events(db: Session, trace_id: uuid.UUID) -> list[TraceEventRead]:
    """Chronological event log: span starts/ends interleaved with recorded events."""
    entries: list[TraceEventRead] = []
    for span in all_spans(db, trace_id):
        common = dict(span_id=span.id, span_name=span.name, span_type=span.span_type)
        entries.append(
            TraceEventRead(
                timestamp=span.start_time, kind="span_start", name=f"start {span.name}", **common
            )
        )
        for event in span.events:
            entries.append(
                TraceEventRead(
                    timestamp=event.timestamp,
                    kind="event",
                    name=event.name,
                    attributes=event.attributes,
                    **common,
                )
            )
        if span.end_time is not None:
            entries.append(
                TraceEventRead(
                    timestamp=span.end_time,
                    kind="span_end",
                    name=f"end {span.name}",
                    status=span.status,
                    attributes=(
                        {"error": span.error.get("message")} if span.error else None
                    ),
                    **common,
                )
            )
    kind_order = {"span_start": 0, "event": 1, "span_end": 2}
    entries.sort(key=lambda e: (e.timestamp, kind_order[e.kind]))
    return entries
