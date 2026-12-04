"""Convert arbitrary Python values into bounded, JSON-serialisable data."""

from __future__ import annotations

import dataclasses
import datetime as dt
import enum
import uuid
from collections.abc import Mapping
from typing import Any

DEFAULT_MAX_STRING = 50_000
DEFAULT_MAX_ITEMS = 500
MAX_DEPTH = 12


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"… [truncated {len(text) - limit} chars]"


def to_jsonable(
    value: Any,
    *,
    max_string: int = DEFAULT_MAX_STRING,
    max_items: int = DEFAULT_MAX_ITEMS,
    _depth: int = 0,
    _seen: set[int] | None = None,
) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else str(value)
    if isinstance(value, str):
        return _truncate(value, max_string)
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, enum.Enum):
        return to_jsonable(value.value, max_string=max_string, max_items=max_items, _depth=_depth)
    if _depth >= MAX_DEPTH:
        return _truncate(repr(value), 200)

    seen = _seen if _seen is not None else set()
    marker = id(value)
    if marker in seen:
        return "<circular reference>"
    seen.add(marker)
    kwargs = dict(max_string=max_string, max_items=max_items, _depth=_depth + 1, _seen=seen)
    try:
        if isinstance(value, Mapping):
            out = {}
            for index, (key, item) in enumerate(value.items()):
                if index >= max_items:
                    out["…"] = f"{len(value) - max_items} more items"
                    break
                out[str(key)] = to_jsonable(item, **kwargs)
            return out
        if isinstance(value, (list, tuple, set, frozenset)):
            items = list(value)
            out_list = [to_jsonable(item, **kwargs) for item in items[:max_items]]
            if len(items) > max_items:
                out_list.append(f"… {len(items) - max_items} more items")
            return out_list
        # pydantic v2 / v1 models (this includes LangChain messages and documents)
        if hasattr(value, "model_dump") and callable(value.model_dump):
            try:
                return to_jsonable(value.model_dump(), **kwargs)
            except Exception:  # noqa: BLE001
                pass
        if hasattr(value, "dict") and callable(value.dict) and hasattr(value, "__fields__"):
            try:
                return to_jsonable(value.dict(), **kwargs)
            except Exception:  # noqa: BLE001
                pass
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return to_jsonable(dataclasses.asdict(value), **kwargs)
        if hasattr(value, "__dict__") and not isinstance(value, type):
            public = {k: v for k, v in vars(value).items() if not k.startswith("_")}
            if public:
                return {"__type__": type(value).__name__, **to_jsonable(public, **kwargs)}
        return _truncate(repr(value), max_string)
    finally:
        seen.discard(marker)
