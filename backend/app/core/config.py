"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "TRACELENS_DATABASE_URL",
            "postgresql+psycopg://postgres:postgres@localhost:5432/tracelens",
        )
    )
    cors_origins: list[str] = field(
        default_factory=lambda: _split_csv(
            os.getenv("TRACELENS_CORS_ORIGINS", "http://localhost:5173,http://localhost:3000")
        )
    )
    # Retrieval results scoring below this similarity are flagged as low-scoring.
    low_score_threshold: float = field(
        default_factory=lambda: float(os.getenv("TRACELENS_LOW_SCORE_THRESHOLD", "0.5"))
    )
    # Spans still "running" this long after their start are reported as interrupted.
    stale_span_seconds: float = field(
        default_factory=lambda: float(os.getenv("TRACELENS_STALE_SPAN_SECONDS", "300"))
    )
    max_spans_per_request: int = field(
        default_factory=lambda: int(os.getenv("TRACELENS_MAX_SPANS_PER_REQUEST", "5000"))
    )
    sse_heartbeat_seconds: float = field(
        default_factory=lambda: float(os.getenv("TRACELENS_SSE_HEARTBEAT_SECONDS", "15"))
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
