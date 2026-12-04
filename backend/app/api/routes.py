"""HTTP API (``/api/v1``)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db, get_sessionmaker
from app.instrumentation.taxonomy import SPAN_STATUSES, SPAN_TYPES
from app.models import Application, Trace
from app.schemas.ingest import IngestRequest, IngestResponse
from app.schemas.read import (
    ApplicationRead,
    ExecutionGraph,
    Page,
    SpanDetail,
    SpanRead,
    TraceDetail,
    TraceDiagnostics,
    TraceEventRead,
    TraceRagView,
    TraceSummary,
)
from app.services import queries
from app.services.diagnostics import diagnose
from app.services.graph import build_graph
from app.services.ingestion import IngestionConflict, ingest
from app.services.live import broker
from app.services.rag import build_rag_view
from app.services.serializers import span_read, trace_detail, trace_summary

router = APIRouter(prefix="/api/v1")
DB = Annotated[Session, Depends(get_db)]


def _require_trace(db: Session, trace_id: uuid.UUID) -> Trace:
    trace = queries.get_trace(db, trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"trace {trace_id} not found")
    return trace


def _check_choice(value: str | None, allowed: list[str], field: str) -> None:
    if value is not None and value not in allowed:
        raise HTTPException(
            status_code=422, detail=f"invalid {field} {value!r}; expected one of {allowed}"
        )


@router.get("/health")
def health(db: DB) -> dict[str, str]:
    db.execute(select(1))
    return {"status": "ok"}


@router.get("/meta")
def meta() -> dict[str, Any]:
    settings = get_settings()
    return {
        "span_types": SPAN_TYPES,
        "statuses": SPAN_STATUSES,
        "low_score_threshold": settings.low_score_threshold,
    }


# --- ingestion ----------------------------------------------------------------------


def _ingest_sync(payload: IngestRequest) -> tuple[IngestResponse, dict[str, Any]]:
    with get_sessionmaker()() as db:
        try:
            trace, spans = ingest(db, payload)
        except IngestionConflict as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        db.refresh(trace, ["application"])
        message = {
            "type": "update",
            "trace": trace_summary(trace).model_dump(mode="json"),
            "spans": [span_read(s).model_dump(mode="json") for s in spans],
        }
        response = IngestResponse(
            trace_id=trace.id, spans_ingested=len(spans), trace_status=trace.status
        )
        return response, message


@router.post("/traces", status_code=201, response_model=IngestResponse)
async def ingest_trace(payload: IngestRequest) -> IngestResponse:
    """Create or update a trace and upsert its spans (idempotent per span id)."""
    limit = get_settings().max_spans_per_request
    if len(payload.spans) > limit:
        raise HTTPException(status_code=413, detail=f"at most {limit} spans per request")
    response, message = await run_in_threadpool(_ingest_sync, payload)
    await broker.publish(str(response.trace_id), message)
    return response


# --- traces -------------------------------------------------------------------------


@router.get("/traces", response_model=Page[TraceSummary])
def list_traces(
    db: DB,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    application: str | None = None,
    status: str | None = None,
    q: Annotated[str | None, Query(description="search name, trace id or application")] = None,
    span_type: str | None = None,
    has_errors: bool | None = None,
    start_after: datetime | None = None,
    start_before: datetime | None = None,
    tag: str | None = None,
    execution_mode: str | None = None,
) -> Page[TraceSummary]:
    _check_choice(status, SPAN_STATUSES, "status")
    _check_choice(span_type, SPAN_TYPES, "span_type")
    traces, total = queries.list_traces(
        db,
        limit=limit,
        offset=offset,
        application=application,
        status=status,
        search=q,
        span_type=span_type,
        has_errors=has_errors,
        start_after=start_after,
        start_before=start_before,
        tag=tag,
        execution_mode=execution_mode,
    )
    return Page(items=[trace_summary(t) for t in traces], total=total, limit=limit, offset=offset)


@router.get("/traces/{trace_id}", response_model=TraceDetail)
def get_trace(trace_id: uuid.UUID, db: DB) -> TraceDetail:
    return trace_detail(_require_trace(db, trace_id))


@router.get("/traces/{trace_id}/spans", response_model=Page[SpanRead])
def get_trace_spans(
    trace_id: uuid.UUID,
    db: DB,
    span_type: str | None = None,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=10000)] = 2000,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[SpanRead]:
    _require_trace(db, trace_id)
    _check_choice(status, SPAN_STATUSES, "status")
    _check_choice(span_type, SPAN_TYPES, "span_type")
    spans, total = queries.list_spans(
        db, trace_id, span_type=span_type, status=status, limit=limit, offset=offset
    )
    return Page(items=[span_read(s) for s in spans], total=total, limit=limit, offset=offset)


@router.get("/traces/{trace_id}/events", response_model=list[TraceEventRead])
def get_trace_events(trace_id: uuid.UUID, db: DB) -> list[TraceEventRead]:
    _require_trace(db, trace_id)
    return queries.trace_events(db, trace_id)


@router.get("/traces/{trace_id}/graph", response_model=ExecutionGraph)
def get_trace_graph(trace_id: uuid.UUID, db: DB) -> ExecutionGraph:
    _require_trace(db, trace_id)
    return build_graph(trace_id, queries.all_spans(db, trace_id))


@router.get("/traces/{trace_id}/diagnostics", response_model=TraceDiagnostics)
def get_trace_diagnostics(trace_id: uuid.UUID, db: DB) -> TraceDiagnostics:
    trace = _require_trace(db, trace_id)
    settings = get_settings()
    return diagnose(
        trace,
        queries.all_spans(db, trace_id),
        low_score_threshold=settings.low_score_threshold,
        stale_after=timedelta(seconds=settings.stale_span_seconds),
    )


@router.get("/traces/{trace_id}/rag", response_model=TraceRagView)
def get_trace_rag(trace_id: uuid.UUID, db: DB) -> TraceRagView:
    trace = _require_trace(db, trace_id)
    return build_rag_view(
        trace, queries.all_spans(db, trace_id), get_settings().low_score_threshold
    )


@router.delete("/traces/{trace_id}", status_code=204)
def delete_trace(trace_id: uuid.UUID, db: DB) -> None:
    trace = _require_trace(db, trace_id)
    db.delete(trace)
    db.commit()


@router.get("/spans/{span_id}", response_model=SpanDetail)
def get_span(span_id: uuid.UUID, db: DB) -> SpanDetail:
    detail = queries.get_span_detail(db, span_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"span {span_id} not found")
    return detail


@router.get("/applications", response_model=list[ApplicationRead])
def list_applications(db: DB) -> list[ApplicationRead]:
    rows = db.execute(
        select(Application, func.count(Trace.id))
        .outerjoin(Trace)
        .group_by(Application.id)
        .order_by(Application.name)
    ).all()
    return [
        ApplicationRead(id=a.id, name=a.name, description=a.description, trace_count=n)
        for a, n in rows
    ]


# --- live streaming -----------------------------------------------------------------


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _snapshot(trace_id: uuid.UUID) -> dict[str, Any] | None:
    with get_sessionmaker()() as db:
        trace = queries.get_trace(db, trace_id)
        if trace is None:
            return None
        return {
            "type": "snapshot",
            "trace": trace_summary(trace).model_dump(mode="json"),
            "spans": [span_read(s).model_dump(mode="json") for s in queries.all_spans(db, trace_id)],
        }


@router.get("/traces/{trace_id}/stream")
async def stream_trace(
    trace_id: uuid.UUID,
    request: Request,
    max_updates: Annotated[int | None, Query(ge=0, description="close after N updates")] = None,
) -> StreamingResponse:
    """Server-Sent Events: a ``snapshot`` event, then an ``update`` per ingestion."""
    key = str(trace_id)
    queue = broker.subscribe(key)  # subscribe before the snapshot so nothing is missed
    snapshot = await run_in_threadpool(_snapshot, trace_id)
    if snapshot is None:
        broker.unsubscribe(key, queue)
        raise HTTPException(status_code=404, detail=f"trace {trace_id} not found")
    heartbeat = get_settings().sse_heartbeat_seconds

    async def events():
        sent = 0
        try:
            yield _sse("snapshot", snapshot)
            while max_updates is None or sent < max_updates:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=heartbeat)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield _sse(message["type"], message)
                sent += 1
        finally:
            broker.unsubscribe(key, queue)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
