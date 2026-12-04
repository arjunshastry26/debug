"""Trace ingestion and retrieval through the HTTP API."""

from __future__ import annotations

import uuid

from tests.conftest import make_span, make_trace, ts


def _agent_trace() -> dict:
    user = make_span("user_query", "user_input", 0, 1, input="What is 2+2?")
    prompt = make_span("build_prompt", "prompt_construction", 2, 4, output="Q: What is 2+2?")
    llm = make_span(
        "chat",
        "llm_invocation",
        5,
        50,
        llm={
            "model": "mock-1",
            "provider": "mock",
            "system_prompt": "You are helpful",
            "user_prompt": "What is 2+2?",
            "tool_calls": [{"id": "c1", "name": "calculator", "arguments": {"expression": "2+2"}}],
            "token_usage": {"input_tokens": 10, "output_tokens": 5},
        },
    )
    tool = make_span(
        "calculator",
        "tool_execution",
        51,
        60,
        tool={"name": "calculator", "arguments": {"expression": "2+2"}, "result": "4"},
        events=[{"name": "tool.started", "timestamp": ts(51)}],
    )
    final = make_span("answer", "final_generation", 61, 70, output="4")
    return make_trace(
        [user, prompt, llm, tool, final],
        name="math_question",
        application="demo-app",
        status="success",
        start_time=ts(0),
        end_time=ts(70),
        input="What is 2+2?",
        output="4",
        metadata={"execution_mode": "mock"},
        tags=["demo"],
    )


def test_ingest_and_get_trace(client):
    payload = _agent_trace()
    res = client.post("/api/v1/traces", json=payload)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["spans_ingested"] == 5
    assert body["trace_status"] == "success"

    trace = client.get(f"/api/v1/traces/{payload['trace']['id']}").json()
    assert trace["name"] == "math_question"
    assert trace["application"] == "demo-app"
    assert trace["span_count"] == 5
    assert trace["error_count"] == 0
    assert trace["duration_ms"] == 70
    assert trace["execution_mode"] == "mock"
    assert trace["input"] == "What is 2+2?"


def test_spans_preserve_order_and_details(client):
    payload = _agent_trace()
    client.post("/api/v1/traces", json=payload)
    res = client.get(f"/api/v1/traces/{payload['trace']['id']}/spans")
    assert res.status_code == 200
    spans = res.json()["items"]
    assert [s["name"] for s in spans] == ["user_query", "build_prompt", "chat", "calculator", "answer"]
    llm = spans[2]
    assert llm["llm"]["tool_calls"][0]["arguments"] == {"expression": "2+2"}
    assert llm["duration_ms"] == 45
    assert spans[3]["tool"]["result"] == "4"
    assert spans[3]["events"][0]["name"] == "tool.started"
    # filter
    only_tools = client.get(
        f"/api/v1/traces/{payload['trace']['id']}/spans", params={"span_type": "tool_execution"}
    ).json()
    assert only_tools["total"] == 1


def test_span_detail_navigation(client):
    payload = _agent_trace()
    client.post("/api/v1/traces", json=payload)
    ids = [s["id"] for s in payload["spans"]]
    detail = client.get(f"/api/v1/spans/{ids[2]}").json()
    assert detail["previous_span_id"] == ids[1]
    assert detail["next_span_id"] == ids[3]
    assert detail["position"] == 2 and detail["total_spans"] == 5
    assert client.get(f"/api/v1/spans/{uuid.uuid4()}").status_code == 404


def test_upsert_span_lifecycle(client):
    """Live mode: a span is first sent running, then completed."""
    trace_id = str(uuid.uuid4())
    span_id = str(uuid.uuid4())
    running = make_trace(
        [make_span("llm", "llm_invocation", 0, None, id=span_id, status="running")],
        id=trace_id,
        status="running",
    )
    assert client.post("/api/v1/traces", json=running).status_code == 201
    span = client.get(f"/api/v1/spans/{span_id}").json()
    assert span["status"] == "running" and span["end_time"] is None

    done = make_trace(
        [make_span("llm", "llm_invocation", 0, 25, id=span_id, status="success", output="hi")],
        id=trace_id,
        status="success",
        end_time=ts(25),
    )
    assert client.post("/api/v1/traces", json=done).status_code == 201
    span = client.get(f"/api/v1/spans/{span_id}").json()
    assert span["status"] == "success" and span["output"] == "hi" and span["duration_ms"] == 25
    trace = client.get(f"/api/v1/traces/{trace_id}").json()
    assert trace["span_count"] == 1 and trace["status"] == "success"


def test_trace_status_derived_when_not_provided(client):
    failing = make_trace(
        [make_span("root", "custom", 0, 10, status="error", error={"type": "ValueError", "message": "x"})]
    )
    body = client.post("/api/v1/traces", json=failing).json()
    assert body["trace_status"] == "error"
    trace = client.get(f"/api/v1/traces/{failing['trace']['id']}").json()
    assert trace["error_count"] == 1
    assert trace["end_time"] is not None


def test_list_traces_filters_and_pagination(client):
    for i in range(5):
        payload = _agent_trace()
        payload["trace"]["name"] = f"query_{i}"
        if i % 2:
            payload["trace"]["status"] = "error"
            payload["trace"]["application"] = "other-app"
        client.post("/api/v1/traces", json=payload)

    page = client.get("/api/v1/traces", params={"limit": 2}).json()
    assert page["total"] == 5 and len(page["items"]) == 2
    assert client.get("/api/v1/traces", params={"status": "error"}).json()["total"] == 2
    assert client.get("/api/v1/traces", params={"application": "demo-app"}).json()["total"] == 3
    assert client.get("/api/v1/traces", params={"q": "query_3"}).json()["total"] == 1
    assert client.get("/api/v1/traces", params={"span_type": "tool_execution"}).json()["total"] == 5
    assert client.get("/api/v1/traces", params={"execution_mode": "mock"}).json()["total"] == 5
    assert client.get("/api/v1/traces", params={"tag": "demo"}).json()["total"] == 5
    assert client.get("/api/v1/traces", params={"status": "bogus"}).status_code == 422
    apps = {a["name"]: a["trace_count"] for a in client.get("/api/v1/applications").json()}
    assert apps == {"demo-app": 3, "other-app": 2}


def test_validation_errors(client):
    bad_type = make_trace([make_span("x", "not_a_type")])
    assert client.post("/api/v1/traces", json=bad_type).status_code == 422
    bad_time = make_trace([make_span("x", "custom", 10, 5)])
    res = client.post("/api/v1/traces", json=bad_time)
    assert res.status_code == 422
    assert "end_time" in res.text
    dup_id = str(uuid.uuid4())
    dup = make_trace([make_span("a", id=dup_id), make_span("b", id=dup_id)])
    assert client.post("/api/v1/traces", json=dup).status_code == 422
    assert client.post("/api/v1/traces", json={"spans": []}).status_code == 422
    assert client.get("/api/v1/traces/not-a-uuid").status_code == 422
    assert client.get(f"/api/v1/traces/{uuid.uuid4()}").status_code == 404


def test_type_aliases_are_normalised(client):
    payload = make_trace([make_span("x", "llm"), make_span("y", "tool", 11, 20)])
    client.post("/api/v1/traces", json=payload)
    spans = client.get(f"/api/v1/traces/{payload['trace']['id']}/spans").json()["items"]
    assert [s["span_type"] for s in spans] == ["llm_invocation", "tool_execution"]


def test_span_cannot_move_between_traces(client):
    span = make_span("x")
    client.post("/api/v1/traces", json=make_trace([span]))
    res = client.post("/api/v1/traces", json=make_trace([span]))
    assert res.status_code == 409


def test_trace_events_log(client):
    payload = _agent_trace()
    client.post("/api/v1/traces", json=payload)
    events = client.get(f"/api/v1/traces/{payload['trace']['id']}/events").json()
    kinds = [e["kind"] for e in events]
    assert kinds.count("span_start") == 5 and kinds.count("span_end") == 5
    assert "event" in kinds
    from datetime import datetime

    timestamps = [datetime.fromisoformat(e["timestamp"]) for e in events]
    assert timestamps == sorted(timestamps)


def test_rag_documents_persisted(client):
    retrieval = make_span(
        "kb_search",
        "retrieval",
        0,
        10,
        retrieval={
            "query": "reset password",
            "top_k": 2,
            "documents": [
                {"document_id": "doc-1", "score": 0.91, "content": "To reset your password..."},
                {"document_id": "doc-2", "score": 0.42, "content": "Billing cycles"},
            ],
        },
    )
    payload = make_trace([retrieval])
    client.post("/api/v1/traces", json=payload)
    span = client.get(f"/api/v1/spans/{retrieval['id']}").json()
    assert [d["document_id"] for d in span["documents"]] == ["doc-1", "doc-2"]
    assert [d["rank"] for d in span["documents"]] == [0, 1]
    assert span["retrieval"]["query"] == "reset password"
    assert "documents" not in span["retrieval"]


def test_delete_trace(client):
    payload = _agent_trace()
    client.post("/api/v1/traces", json=payload)
    tid = payload["trace"]["id"]
    assert client.delete(f"/api/v1/traces/{tid}").status_code == 204
    assert client.get(f"/api/v1/traces/{tid}").status_code == 404
