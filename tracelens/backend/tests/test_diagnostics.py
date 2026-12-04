"""Deterministic failure detection."""

from __future__ import annotations

import uuid

from tests.conftest import make_span, make_trace


def _issues(client, spans, **trace_kwargs):
    payload = make_trace(spans, **trace_kwargs)
    assert client.post("/api/v1/traces", json=payload).status_code == 201, payload
    body = client.get(f"/api/v1/traces/{payload['trace']['id']}/diagnostics").json()
    return body["issues"]


def _types(issues):
    return [i["issue_type"] for i in issues]


def test_clean_trace_has_no_issues(client):
    llm = make_span("llm", "llm_invocation", 0, 10, llm={"response_text": "Hello"})
    assert _issues(client, [llm], status="success") == []


def test_failed_llm_with_provider_hint(client):
    llm = make_span("llm", "llm_invocation", 0, 10, status="error", llm={"model": "gpt-x"},
                    error={"type": "RateLimitError", "message": "Error 429: rate limit exceeded"})
    issues = _issues(client, [llm])
    assert _types(issues) == ["llm_invocation_failed"]
    assert issues[0]["evidence"]["model"] == "gpt-x"
    assert "rate limiting" in issues[0]["suggestion"]


def test_tool_exception_links_to_producing_llm(client):
    llm = make_span("llm", "llm_invocation", 0, 10, llm={
        "tool_calls": [{"id": "c1", "name": "get_order", "arguments": {"order_id": "9999"}}]})
    tool = make_span("get_order", "tool_execution", 11, 20, status="error",
                     tool={"name": "get_order", "arguments": {"order_id": "9999"}, "tool_call_id": "c1"},
                     error={"type": "KeyError", "message": "order 9999 not found",
                            "stacktrace": "Traceback...\nKeyError: 'order 9999 not found'"})
    issues = _issues(client, [llm, tool])
    issue = next(i for i in issues if i["issue_type"] == "tool_execution_exception")
    assert issue["span_id"] == tool["id"]
    assert issue["evidence"]["arguments_produced_by_span"] == llm["id"]
    assert issue["evidence"]["arguments"] == {"order_id": "9999"}
    assert issue["evidence"]["stacktrace_tail"][-1].startswith("KeyError")


def test_missing_tool_arguments(client):
    tools = [{"type": "function", "function": {"name": "get_order", "parameters": {
        "type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}]
    llm = make_span("llm", "llm_invocation", 0, 10, llm={
        "available_tools": tools, "tool_calls": [{"name": "get_order", "arguments": {}}]})
    tool = make_span("get_order", "tool_execution", 11, 12, tool={
        "name": "get_order", "arguments": {}, "args_schema": {"required": ["order_id"]}})
    issues = _issues(client, [llm, tool])
    missing = [i for i in issues if i["issue_type"] == "missing_tool_arguments"]
    assert {i["span_id"] for i in missing} == {llm["id"], tool["id"]}
    assert all(i["evidence"]["missing"] == ["order_id"] for i in missing)


def test_unknown_tool_and_malformed_arguments(client):
    tools = [{"name": "search", "parameters": {"required": []}}]
    llm = make_span("llm", "llm_invocation", 0, 10, llm={
        "available_tools": tools,
        "tool_calls": [{"name": "delete_db", "arguments": {}},
                       {"name": "search", "arguments": None, "raw_arguments": '{"q": "x"'}]})
    issues = _issues(client, [llm])
    assert set(_types(issues)) == {"unknown_tool_selected", "invalid_structured_output"}


def test_structured_output_schema_violation(client):
    schema = {"type": "object", "required": ["action", "confidence"],
              "properties": {"action": {"enum": ["answer", "use_tool"]}, "confidence": {"type": "number"}}}
    decision = make_span("decide", "agent_decision", 0, 5, output='{"action": "dance"}',
                         metadata={"output_schema": schema})
    issues = _issues(client, [decision])
    assert _types(issues) == ["invalid_structured_output"]
    problems = issues[0]["evidence"]["problems"]
    assert any("confidence" in p for p in problems) and any("dance" in p for p in problems)

    bad_json = make_span("decide", "agent_decision", 0, 5, output="not json",
                         metadata={"output_schema": schema})
    assert _types(_issues(client, [bad_json])) == ["invalid_structured_output"]


def test_empty_model_response(client):
    llm = make_span("llm", "llm_invocation", 0, 10, output="",
                    llm={"response_text": "  ", "response_metadata": {"finish_reason": "length"}})
    issues = _issues(client, [llm])
    assert _types(issues) == ["empty_model_response"]
    assert issues[0]["evidence"]["finish_reason"] == "length"


def test_retrieval_problems(client):
    failed = make_span("r1", "retrieval", 0, 5, status="error", error={"type": "ConnectionError", "message": "down"})
    empty = make_span("r2", "retrieval", 6, 8, retrieval={"query": "x", "documents": []})
    low = make_span("r3", "retrieval", 9, 12, retrieval={"query": "x", "documents": [
        {"document_id": "d1", "score": 0.2, "content": "unrelated text about billing"},
        {"document_id": "d2", "score": 0.1, "content": ""}]})
    issues = _issues(client, [failed, empty, low])
    by_span = {}
    for issue in issues:
        by_span.setdefault(issue["span_id"], []).append(issue["issue_type"])
    assert by_span[failed["id"]] == ["failed_retrieval"]
    assert by_span[empty["id"]] == ["failed_retrieval"]
    assert set(by_span[low["id"]]) == {"failed_retrieval", "low_score_retrieval"}


def test_missing_context_inferred_and_recorded(client):
    retrieval = make_span("kb", "retrieval", 0, 5, retrieval={"query": "reset", "documents": [
        {"document_id": "kb-1", "score": 0.9, "content": "Passwords are reset from Settings > Security."}]})
    llm = make_span("llm", "llm_invocation", 6, 10, llm={
        "system_prompt": "Answer the question.", "user_prompt": "How do I reset?", "response_text": "No idea"})
    assert "missing_context" in _types(_issues(client, [retrieval, llm]))

    retrieval2 = make_span("kb", "retrieval", 0, 5, retrieval={"query": "reset", "documents": [
        {"document_id": "kb-1", "score": 0.9, "content": "Passwords are reset from Settings > Security."}]})
    llm2 = make_span("llm", "llm_invocation", 6, 10, llm={
        "context": ["Passwords are reset from Settings > Security."], "response_text": "Go to settings"})
    assert "missing_context" not in _types(_issues(client, [retrieval2, llm2]))

    marked = make_span("kb", "retrieval", 0, 5, retrieval={"documents": [
        {"document_id": "kb-1", "score": 0.9, "content": "text", "used_in_context": False}]})
    assert "missing_context" in _types(_issues(client, [marked]))


def test_interrupted_and_never_finished(client):
    interrupted = make_span("llm", "llm_invocation", 0, 5, status="interrupted")
    running = make_span("tool", "tool_execution", 6, None, status="running")
    issues = _issues(client, [interrupted, running], status="error")
    assert _types(issues) == ["interrupted_execution", "interrupted_execution"]
    assert "never finished" in issues[1]["title"]


def test_invalid_parent_child(client):
    parent = make_span("parent", "custom", 10, 20)
    early_child = make_span("child", "custom", 0, 30, parent=parent["id"])
    orphan = make_span("orphan", "custom", 40, 41, parent=str(uuid.uuid4()))
    issues = _issues(client, [parent, early_child, orphan])
    pc = [i for i in issues if i["issue_type"] == "invalid_parent_child"]
    assert len(pc) == 2
    texts = " ".join(i["description"] for i in pc)
    assert "starts before its parent" in texts and "ends after its parent" in texts
    assert "does not exist" in texts
