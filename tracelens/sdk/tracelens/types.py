"""Span taxonomy (mirrors the backend)."""

from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    """``enum.StrEnum`` equivalent that also works on Python 3.10."""

    def __str__(self) -> str:
        return str(self.value)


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


class Status(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    INTERRUPTED = "interrupted"


_VALUES = {t.value for t in SpanType}


def infer_span_type(name: str, explicit: str | None = None) -> str:
    """Use the explicit type, else the span name if it is a known type, else custom."""
    if explicit:
        return SpanType(explicit).value if explicit in _VALUES else explicit
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    return key if key in _VALUES else SpanType.CUSTOM.value
