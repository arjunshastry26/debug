"""The TraceLens span taxonomy.

Every recorded operation is classified as one of ``SPAN_TYPES``. Ingestion accepts a
few common aliases (e.g. the names LangChain uses for run types) and normalises them.
"""

from __future__ import annotations

from enum import StrEnum


class SpanType(StrEnum):
    USER_INPUT = "user_input"
    PROMPT_CONSTRUCTION = "prompt_construction"
    LLM_INVOCATION = "llm_invocation"
    AGENT_DECISION = "agent_decision"
    TOOL_SELECTION = "tool_selection"
    TOOL_EXECUTION = "tool_execution"
    RETRIEVAL = "retrieval"
    EMBEDDING = "embedding"
    CUSTOM = "custom"
    FINAL_GENERATION = "final_generation"


class SpanStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    INTERRUPTED = "interrupted"


SPAN_TYPES = [t.value for t in SpanType]
SPAN_STATUSES = [s.value for s in SpanStatus]

_TYPE_ALIASES: dict[str, SpanType] = {
    "input": SpanType.USER_INPUT,
    "user_query": SpanType.USER_INPUT,
    "prompt": SpanType.PROMPT_CONSTRUCTION,
    "llm": SpanType.LLM_INVOCATION,
    "chat_model": SpanType.LLM_INVOCATION,
    "generation": SpanType.LLM_INVOCATION,
    "decision": SpanType.AGENT_DECISION,
    "agent": SpanType.AGENT_DECISION,
    "tool": SpanType.TOOL_EXECUTION,
    "tool_call": SpanType.TOOL_EXECUTION,
    "retriever": SpanType.RETRIEVAL,
    "embedding_generation": SpanType.EMBEDDING,
    "embeddings": SpanType.EMBEDDING,
    "chain": SpanType.CUSTOM,
    "graph_node": SpanType.CUSTOM,
    "final_response": SpanType.FINAL_GENERATION,
    "final": SpanType.FINAL_GENERATION,
}

_STATUS_ALIASES: dict[str, SpanStatus] = {
    "ok": SpanStatus.SUCCESS,
    "completed": SpanStatus.SUCCESS,
    "succeeded": SpanStatus.SUCCESS,
    "failed": SpanStatus.ERROR,
    "failure": SpanStatus.ERROR,
    "exception": SpanStatus.ERROR,
    "cancelled": SpanStatus.INTERRUPTED,
    "canceled": SpanStatus.INTERRUPTED,
    "in_progress": SpanStatus.RUNNING,
    "started": SpanStatus.RUNNING,
}


def normalize_span_type(value: str) -> str:
    key = value.strip().lower().replace("-", "_").replace(" ", "_")
    if key in SPAN_TYPES:
        return key
    if key in _TYPE_ALIASES:
        return _TYPE_ALIASES[key].value
    raise ValueError(f"unknown span type {value!r}; expected one of {', '.join(SPAN_TYPES)}")


def normalize_status(value: str) -> str:
    key = value.strip().lower()
    if key in SPAN_STATUSES:
        return key
    if key in _STATUS_ALIASES:
        return _STATUS_ALIASES[key].value
    raise ValueError(f"unknown status {value!r}; expected one of {', '.join(SPAN_STATUSES)}")
