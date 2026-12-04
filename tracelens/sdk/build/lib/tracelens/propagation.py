"""W3C Trace Context propagation across process boundaries.

TraceLens trace ids are 128-bit UUIDs, so they map 1:1 onto W3C/OpenTelemetry trace
ids. TraceLens span ids are UUIDs (128-bit) while W3C span ids are 64-bit, so the
full span id travels in ``tracestate`` (``tracelens=<hex>``); ``traceparent`` carries
the first 64 bits for compatibility with other OTel-aware systems.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, MutableMapping

_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def format_traceparent(trace_id: uuid.UUID, span_id: uuid.UUID | None) -> str:
    span_hex = span_id.hex[:16] if span_id is not None else "0" * 15 + "1"
    return f"00-{trace_id.hex}-{span_hex}-01"


def inject(headers: MutableMapping[str, str], trace_id: uuid.UUID, span_id: uuid.UUID | None) -> None:
    headers["traceparent"] = format_traceparent(trace_id, span_id)
    if span_id is not None:
        existing = headers.get("tracestate", "")
        entries = [e for e in existing.split(",") if e.strip() and not e.strip().startswith("tracelens=")]
        headers["tracestate"] = ",".join([f"tracelens={span_id.hex}", *entries])


def extract(headers: Mapping[str, str]) -> tuple[uuid.UUID, uuid.UUID | None] | None:
    """Return (trace_id, parent_span_id) from incoming headers, or None."""
    lowered = {k.lower(): v for k, v in headers.items()}
    match = _TRACEPARENT.match(lowered.get("traceparent", "").strip().lower())
    if not match:
        return None
    trace_id = uuid.UUID(hex=match.group(1))
    parent: uuid.UUID | None = None
    for entry in lowered.get("tracestate", "").split(","):
        key, _, value = entry.strip().partition("=")
        if key == "tracelens":
            try:
                parent = uuid.UUID(hex=value)
            except ValueError:
                parent = None
    if parent is None and match.group(2) != "0" * 15 + "1":
        parent = uuid.UUID(hex=match.group(2) + "0" * 16)
    return trace_id, parent
