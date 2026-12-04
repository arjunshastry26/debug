"""Test fixtures.

Tests run against ``TRACELENS_TEST_DATABASE_URL`` (PostgreSQL in CI / docker) and fall
back to in-memory SQLite so they also run without a database server.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "backend", ROOT / "sdk", ROOT):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from app.database.session import Base, reset_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app import models  # noqa: E402,F401

TEST_DB_URL = os.getenv("TRACELENS_TEST_DATABASE_URL", "sqlite://")


@pytest.fixture(scope="session")
def engine():
    engine = reset_engine(TEST_DB_URL)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def clean_db(engine):
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture
def app(engine):
    return create_app(initialize_database=False)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def ts(ms: float) -> str:
    return (T0 + timedelta(milliseconds=ms)).isoformat()


def make_span(
    name: str,
    span_type: str = "custom",
    start: float = 0,
    end: float | None = 10,
    parent: str | None = None,
    **extra,
) -> dict:
    span = {
        "id": extra.pop("id", str(uuid.uuid4())),
        "name": name,
        "span_type": span_type,
        "start_time": ts(start),
        "parent_span_id": parent,
    }
    if end is not None:
        span["end_time"] = ts(end)
    span.update(extra)
    return span


def make_trace(spans: list[dict], **extra) -> dict:
    trace = {"id": extra.pop("id", str(uuid.uuid4())), "name": extra.pop("name", "test_trace")}
    trace.update(extra)
    return {"trace": trace, "spans": spans}


@pytest.fixture
def live_server(engine):
    """Run the API in a real uvicorn server (needed for SSE and HTTP exporters)."""
    import socket
    import threading
    import time

    import uvicorn

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(initialize_database=False), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    assert server.started, "uvicorn did not start"
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)
