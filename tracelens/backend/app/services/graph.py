"""Build the execution graph of a trace from its recorded spans.

Nothing here is hard-coded: every node is a stored span.

Edges
-----
* ``child``: parent span -> a child span that has no earlier finished sibling
  (normally the first child; several when children run concurrently).
* ``sequence``: sibling -> the next sibling that started after it finished. When
  siblings overlap (concurrent execution) the edge comes from the latest sibling that
  had finished before the next one started, so parallel branches stay visible.

Top-level spans (no parent) are chained with ``sequence`` edges in the same way,
which yields the familiar "User Query -> Prompt -> LLM -> Tool -> ..." flow.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Protocol

from app.schemas.read import ExecutionGraph, GraphEdge, GraphNode

# Clock-skew tolerance when deciding whether one span finished before another began.
TOLERANCE = timedelta(milliseconds=1)


class SpanLike(Protocol):
    id: uuid.UUID
    parent_span_id: uuid.UUID | None
    name: str
    span_type: str
    status: str
    start_time: datetime
    end_time: datetime | None
    duration_ms: float | None
    sequence: int


def execution_order(spans: Sequence[SpanLike]) -> list[SpanLike]:
    return sorted(spans, key=lambda s: (s.start_time, s.sequence))


def _resolve_parents(spans: Sequence[SpanLike]) -> tuple[dict[uuid.UUID, uuid.UUID | None], set]:
    """Return an effective parent map. Orphans and cycle members become roots."""
    ids = {s.id for s in spans}
    declared = {s.id: s.parent_span_id for s in spans}
    effective: dict[uuid.UUID, uuid.UUID | None] = {}
    orphans: set[uuid.UUID] = set()
    for span in spans:
        parent = declared[span.id]
        if parent is not None and parent not in ids:
            orphans.add(span.id)
            parent = None
        effective[span.id] = parent
    # Break cycles: walk up from each span; if we revisit, detach the starting span.
    for span in spans:
        seen = {span.id}
        current = effective[span.id]
        while current is not None:
            if current in seen:
                orphans.add(span.id)
                effective[span.id] = None
                break
            seen.add(current)
            current = effective.get(current)
    return effective, orphans


def _sequence_edges(
    parent_key: str | None, children: list[SpanLike]
) -> list[tuple[str | None, str, str]]:
    """Return (source, target, kind) edges for an ordered sibling group."""
    edges: list[tuple[str | None, str, str]] = []
    for index, child in enumerate(children):
        predecessor: SpanLike | None = None
        for candidate in children[:index]:
            if candidate.end_time is None:
                continue
            if candidate.end_time <= child.start_time + TOLERANCE:
                if predecessor is None or candidate.end_time >= predecessor.end_time:  # type: ignore[operator]
                    predecessor = candidate
        if predecessor is not None:
            edges.append((str(predecessor.id), str(child.id), "sequence"))
        elif parent_key is not None:
            edges.append((parent_key, str(child.id), "child"))
    return edges


def build_graph(trace_id: uuid.UUID, spans: Sequence[SpanLike]) -> ExecutionGraph:
    ordered = execution_order(spans)
    if not ordered:
        return ExecutionGraph(
            trace_id=trace_id, nodes=[], edges=[], root_ids=[], execution_order=[], max_depth=0
        )
    parents, orphans = _resolve_parents(ordered)
    children: dict[uuid.UUID | None, list[SpanLike]] = defaultdict(list)
    for span in ordered:
        children[parents[span.id]].append(span)

    depth: dict[uuid.UUID, int] = {}

    def _depth(span_id: uuid.UUID) -> int:
        if span_id not in depth:
            parent = parents[span_id]
            depth[span_id] = 0 if parent is None else _depth(parent) + 1
        return depth[span_id]

    descendants: dict[uuid.UUID, int] = {}
    error_below: dict[uuid.UUID, bool] = {}
    status_of = {s.id: s.status for s in ordered}

    def _walk(span_id: uuid.UUID) -> tuple[int, bool]:
        if span_id in descendants:
            return descendants[span_id], error_below[span_id]
        count, failed = 0, False
        for child in children.get(span_id, []):
            sub_count, sub_failed = _walk(child.id)
            count += 1 + sub_count
            failed = failed or sub_failed or status_of[child.id] == "error"
        descendants[span_id], error_below[span_id] = count, failed
        return count, failed

    trace_start = ordered[0].start_time
    nodes = []
    for order, span in enumerate(ordered):
        count, failed = _walk(span.id)
        parent = parents[span.id]
        nodes.append(
            GraphNode(
                id=str(span.id),
                parent_id=str(parent) if parent else None,
                name=span.name,
                span_type=span.span_type,
                status=span.status,
                duration_ms=span.duration_ms,
                start_offset_ms=round((span.start_time - trace_start).total_seconds() * 1000, 3),
                depth=_depth(span.id),
                order=order,
                child_count=len(children.get(span.id, [])),
                descendant_count=count,
                has_error_descendant=failed,
                orphan=span.id in orphans,
            )
        )

    edges: list[GraphEdge] = []
    for parent_id, group in children.items():
        key = str(parent_id) if parent_id is not None else None
        for source, target, kind in _sequence_edges(key, group):
            edges.append(GraphEdge(id=f"{kind}:{source}->{target}", source=source, target=target, kind=kind))  # type: ignore[arg-type]

    return ExecutionGraph(
        trace_id=trace_id,
        nodes=nodes,
        edges=edges,
        root_ids=[str(s.id) for s in children.get(None, [])],
        execution_order=[str(s.id) for s in ordered],
        max_depth=max(depth.values()) if depth else 0,
    )
