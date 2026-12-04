"""Response models for the read APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ApplicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None = None
    trace_count: int = 0


class TraceSummary(BaseModel):
    id: uuid.UUID
    name: str
    application: str
    status: str
    start_time: datetime
    end_time: datetime | None
    duration_ms: float | None
    span_count: int
    error_count: int
    tags: list[str] | None = None
    execution_mode: str | None = None


class TraceDetail(TraceSummary):
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] | None = None


class SpanEventRead(BaseModel):
    id: uuid.UUID
    span_id: uuid.UUID
    trace_id: uuid.UUID
    name: str
    timestamp: datetime
    attributes: dict[str, Any] | None = None


class RetrievalDocumentRead(BaseModel):
    id: uuid.UUID
    document_id: str
    rank: int
    score: float | None
    content: str | None
    metadata: dict[str, Any] | None = None
    used_in_context: bool | None = None


class SpanRead(BaseModel):
    id: uuid.UUID
    trace_id: uuid.UUID
    parent_span_id: uuid.UUID | None
    sequence: int
    name: str
    span_type: str
    status: str
    start_time: datetime
    end_time: datetime | None
    duration_ms: float | None
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    llm: dict[str, Any] | None = None
    tool: dict[str, Any] | None = None
    retrieval: dict[str, Any] | None = None
    events: list[SpanEventRead] = []
    documents: list[RetrievalDocumentRead] = []


class SpanDetail(SpanRead):
    """A span plus its navigational neighbourhood within the trace."""

    children_ids: list[uuid.UUID] = []
    previous_span_id: uuid.UUID | None = None
    next_span_id: uuid.UUID | None = None
    position: int = 0
    total_spans: int = 0


class TraceEventRead(BaseModel):
    """One entry of a trace's chronological event log."""

    timestamp: datetime
    kind: str  # span_start | span_end | event
    name: str
    span_id: uuid.UUID
    span_name: str
    span_type: str
    status: str | None = None
    attributes: dict[str, Any] | None = None


class GraphNode(BaseModel):
    id: str
    parent_id: str | None
    name: str
    span_type: str
    status: str
    duration_ms: float | None
    start_offset_ms: float
    depth: int
    order: int
    child_count: int
    descendant_count: int
    has_error_descendant: bool
    orphan: bool = False


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    kind: str  # "child" (parent -> child) | "sequence" (previous sibling -> next sibling)


class ExecutionGraph(BaseModel):
    trace_id: uuid.UUID
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    root_ids: list[str]
    execution_order: list[str]
    max_depth: int


class DiagnosticIssue(BaseModel):
    id: str
    issue_type: str
    severity: str  # error | warning
    span_id: uuid.UUID | None
    span_name: str | None
    title: str
    description: str
    evidence: dict[str, Any]
    suggestion: str


class TraceDiagnostics(BaseModel):
    trace_id: uuid.UUID
    issues: list[DiagnosticIssue]
    error_count: int
    warning_count: int


class RagDocumentView(BaseModel):
    id: uuid.UUID
    document_id: str
    rank: int
    score: float | None
    content: str | None
    metadata: dict[str, Any] | None = None
    in_context: bool | None
    in_context_source: str  # recorded | inferred | unknown
    low_score: bool
    empty: bool


class RagStage(BaseModel):
    stage: str
    span_id: uuid.UUID | None
    span_name: str | None
    status: str | None
    summary: str | None = None


class RagRetrievalView(BaseModel):
    span_id: uuid.UUID
    span_name: str
    status: str
    user_query: str | None
    search_query: str | None
    top_k: int | None
    score_threshold: float | None
    embedding_model: str | None
    documents: list[RagDocumentView]
    stages: list[RagStage]
    llm_span_id: uuid.UUID | None
    llm_context: Any = None
    generated_response: Any = None
    warnings: list[str]


class TraceRagView(BaseModel):
    trace_id: uuid.UUID
    low_score_threshold: float
    retrievals: list[RagRetrievalView]
