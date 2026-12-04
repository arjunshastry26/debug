"""ORM models.

Tables: applications, traces, spans, span_events, retrieval_documents.

Note: ``spans.parent_span_id`` intentionally has no self-referencing foreign key.
Spans arrive incrementally (live streaming) and possibly out of order, and TraceLens
must be able to *store and report* broken parent/child relationships rather than
reject them at ingestion time. It is indexed instead.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.database.types import JSONType, UTCDateTime


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    traces: Mapped[list[Trace]] = relationship(back_populates="application")


class Trace(Base):
    __tablename__ = "traces"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True, default="running")
    start_time: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    end_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    input: Mapped[object | None] = mapped_column(JSONType, nullable=True)
    output: Mapped[object | None] = mapped_column(JSONType, nullable=True)
    attributes: Mapped[dict | None] = mapped_column("metadata", JSONType, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    span_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    application: Mapped[Application] = relationship(back_populates="traces")
    spans: Mapped[list[Span]] = relationship(
        back_populates="trace", cascade="all, delete-orphan", passive_deletes=True
    )


class Span(Base):
    __tablename__ = "spans"
    __table_args__ = (
        Index("ix_spans_trace_order", "trace_id", "start_time", "sequence"),
        Index("ix_spans_trace_parent", "trace_id", "parent_span_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    parent_span_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(255))
    span_type: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    end_time: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    input: Mapped[object | None] = mapped_column(JSONType, nullable=True)
    output: Mapped[object | None] = mapped_column(JSONType, nullable=True)
    attributes: Mapped[dict | None] = mapped_column("metadata", JSONType, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    # Type-specific structured details (validated by the ingestion schemas).
    llm: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    tool: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    retrieval: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    trace: Mapped[Trace] = relationship(back_populates="spans")
    events: Mapped[list[SpanEvent]] = relationship(
        back_populates="span",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SpanEvent.timestamp",
    )
    documents: Mapped[list[RetrievalDocument]] = relationship(
        back_populates="span",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RetrievalDocument.rank",
    )


class SpanEvent(Base):
    __tablename__ = "span_events"
    __table_args__ = (Index("ix_span_events_trace_time", "trace_id", "timestamp"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    span_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spans.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime)
    attributes: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    span: Mapped[Span] = relationship(back_populates="events")


class RetrievalDocument(Base):
    __tablename__ = "retrieval_documents"
    __table_args__ = (Index("ix_retrieval_documents_span_rank", "span_id", "rank"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    span_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("spans.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(String(512), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict | None] = mapped_column("metadata", JSONType, nullable=True)
    used_in_context: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    span: Mapped[Span] = relationship(back_populates="documents")
