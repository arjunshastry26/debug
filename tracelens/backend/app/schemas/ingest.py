"""Ingestion payloads (``POST /api/v1/traces``).

A single request carries a trace header plus any number of spans. The endpoint has
upsert semantics so the SDK can stream a trace incrementally: send a span when it
starts (status ``running``) and again when it finishes.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.instrumentation.taxonomy import normalize_span_type, normalize_status


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class ErrorInfo(_Model):
    type: str | None = Field(default=None, max_length=512)
    message: str | None = None
    stacktrace: str | None = None
    attributes: dict[str, Any] | None = None


class ToolCall(_Model):
    id: str | None = None
    name: str
    arguments: Any = None
    # Raw (possibly unparseable) argument string as emitted by the model.
    raw_arguments: str | None = None


class LLMDetails(_Model):
    model: str | None = None
    provider: str | None = None
    system_prompt: str | None = None
    user_prompt: str | None = None
    # Context supplied to the model: retrieved passages, prior messages, tool results.
    context: Any = None
    messages: list[Any] | None = None
    parameters: dict[str, Any] | None = None
    available_tools: list[Any] | None = None
    tool_calls: list[ToolCall] | None = None
    response_text: str | None = None
    structured_output: Any = None
    raw_response: Any = None
    token_usage: dict[str, Any] | None = None
    response_metadata: dict[str, Any] | None = None
    # Optional JSON-schema-like contract the structured output must satisfy.
    output_schema: dict[str, Any] | None = None
    is_mock: bool | None = None


class ToolDetails(_Model):
    name: str
    arguments: Any = None
    result: Any = None
    status: str | None = None
    # Optional argument contract, e.g. {"required": ["order_id"], "properties": {...}}.
    args_schema: dict[str, Any] | None = None
    tool_call_id: str | None = None


class RetrievedDocumentIn(_Model):
    document_id: str = Field(max_length=512)
    rank: int | None = Field(default=None, ge=0)
    score: float | None = None
    content: str | None = None
    metadata: dict[str, Any] | None = None
    used_in_context: bool | None = None


class RetrievalDetails(_Model):
    query: str | None = None
    search_query: str | None = None
    top_k: int | None = None
    score_threshold: float | None = None
    embedding_model: str | None = None
    vector_store: str | None = None
    documents: list[RetrievedDocumentIn] | None = None


class EventIn(_Model):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    timestamp: datetime
    attributes: dict[str, Any] | None = None

    @field_validator("timestamp")
    @classmethod
    def _tz(cls, v: datetime) -> datetime:
        return _aware(v)  # type: ignore[return-value]


class SpanIn(_Model):
    id: uuid.UUID
    parent_span_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    span_type: str = "custom"
    status: str | None = None
    start_time: datetime
    end_time: datetime | None = None
    sequence: int | None = Field(default=None, ge=0)
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] | None = None
    error: ErrorInfo | None = None
    llm: LLMDetails | None = None
    tool: ToolDetails | None = None
    retrieval: RetrievalDetails | None = None
    events: list[EventIn] | None = None

    @field_validator("span_type")
    @classmethod
    def _type(cls, v: str) -> str:
        return normalize_span_type(v)

    @field_validator("status")
    @classmethod
    def _status(cls, v: str | None) -> str | None:
        return normalize_status(v) if v is not None else None

    @field_validator("start_time", "end_time")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _aware(v)

    @model_validator(mode="after")
    def _check(self) -> SpanIn:
        if self.end_time is not None and self.end_time < self.start_time:
            raise ValueError("end_time must not precede start_time")
        if self.parent_span_id is not None and self.parent_span_id == self.id:
            raise ValueError("a span cannot be its own parent")
        if self.status is None:
            if self.error is not None:
                self.status = "error"
            else:
                self.status = "running" if self.end_time is None else "success"
        return self


class TraceIn(_Model):
    id: uuid.UUID | None = None
    # Required when the trace is first created; optional on later (partial) updates.
    name: str | None = Field(default=None, min_length=1, max_length=255)
    application: str = Field(default="default", min_length=1, max_length=255)
    status: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    input: Any = None
    output: Any = None
    metadata: dict[str, Any] | None = None
    tags: list[str] | None = None

    @field_validator("status")
    @classmethod
    def _status(cls, v: str | None) -> str | None:
        return normalize_status(v) if v is not None else None

    @field_validator("start_time", "end_time")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _aware(v)

    @model_validator(mode="after")
    def _check(self) -> TraceIn:
        if self.start_time and self.end_time and self.end_time < self.start_time:
            raise ValueError("end_time must not precede start_time")
        return self


class IngestRequest(_Model):
    trace: TraceIn
    spans: list[SpanIn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> IngestRequest:
        seen: set[uuid.UUID] = set()
        for span in self.spans:
            if span.id in seen:
                raise ValueError(f"duplicate span id {span.id} in request")
            seen.add(span.id)
        return self


class IngestResponse(BaseModel):
    trace_id: uuid.UUID
    spans_ingested: int
    trace_status: str
