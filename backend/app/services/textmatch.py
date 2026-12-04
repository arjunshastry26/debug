"""Helpers for deciding whether recorded text appears inside another recorded value."""

from __future__ import annotations

import json
import re
from typing import Any

_WS = re.compile(r"\s+")


def flatten_text(value: Any) -> str:
    """Serialise any JSON-like value into one normalised lowercase string."""
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
            # JSON-escaped newlines should not prevent a match.
            text = text.replace("\\n", " ").replace('\\"', '"')
        except (TypeError, ValueError):
            text = str(value)
    return _WS.sub(" ", text).strip().lower()


def snippet_key(text: str | None, length: int = 60) -> str:
    return _WS.sub(" ", (text or "")).strip().lower()[:length]


def contains_snippet(haystack: str, text: str | None, length: int = 60) -> bool:
    key = snippet_key(text, length)
    return bool(key) and key in haystack


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False
