"""Integration: run the LangGraph demo agent and inspect its traces via the API."""

from __future__ import annotations

import pytest

from demo.agent import SCENARIOS, main, make_traced_agent, run_question
from tracelens import TraceLens


@pytest.fixture
def demo_agent(client):
    def send(payload):
        response = client.post("/api/v1/traces", json=payload)
        assert response.status_code == 201, response.text

    tl = TraceLens(transport=send, background=False, application="demo-test")
    graph, info = make_traced_agent(tl, latency_scale=0)
    assert info["is_mock"] is True
    return graph


def _spans(client, trace_id):
    return client.get(f"/api/v1/traces/{trace_id}/spans").json()["items"]


def test_demo_order_trace_graph_retrievable(client, demo_agent):
    trace_id, answer = run_question(demo_agent, SCENARIOS["order"], "order")
    assert "1042 is shipped" in answer

    trace = client.get(f"/api/v1/traces/{trace_id}").json()
    assert trace["status"] == "success"
    assert trace["execution_mode"] == "mock"
    assert trace["output"] == answer

    spans = _spans(client, trace_id)
    graph = client.get(f"/api/v1/traces/{trace_id}/graph").json()
    assert {n["id"] for n in graph["nodes"]} == {s["id"] for s in spans}
    assert graph["execution_order"] == [s["id"] for s in spans]
    assert len(graph["root_ids"]) == 1
    by_id = {s["id"]: s for s in spans}
    assert by_id[graph["root_ids"][0]]["name"] == "support_agent"
    # every edge connects recorded spans
    assert all(e["source"] in by_id and e["target"] in by_id for e in graph["edges"])

    types = [s["span_type"] for s in spans]
    for expected in ("user_input", "prompt_construction", "llm_invocation", "agent_decision",
                     "tool_selection", "tool_execution", "final_generation"):
        assert expected in types, expected
    # execution order of the key operations follows the agent loop
    sequence = [t for t in types if t in ("user_input", "llm_invocation", "tool_execution", "final_generation")]
    assert sequence == ["user_input", "llm_invocation", "tool_execution", "llm_invocation", "final_generation"]

    llm = next(s for s in spans if s["span_type"] == "llm_invocation")
    assert llm["llm"]["is_mock"] is True
    assert llm["llm"]["provider"] == "mock"
    assert llm["llm"]["tool_calls"][0] == {
        "id": llm["llm"]["tool_calls"][0]["id"], "name": "get_order_status", "arguments": {"order_id": "1042"}}
    tool = next(s for s in spans if s["span_type"] == "tool_execution" and s["name"] == "get_order_status")
    assert tool["tool"]["result"]["status"] == "shipped" if isinstance(tool["tool"]["result"], dict) else "shipped" in tool["tool"]["result"]
    assert client.get(f"/api/v1/traces/{trace_id}/diagnostics").json()["issues"] == []


def test_demo_rag_trace(client, demo_agent):
    trace_id, answer = run_question(demo_agent, SCENARIOS["password"], "password")
    assert "Settings > Security" in answer
    rag = client.get(f"/api/v1/traces/{trace_id}/rag").json()
    assert len(rag["retrievals"]) == 1
    view = rag["retrievals"][0]
    docs = {d["document_id"]: d for d in view["documents"]}
    assert docs["kb-001"]["in_context"] is True and docs["kb-001"]["in_context_source"] == "recorded"
    assert view["stages"][1]["span_name"] == "embed_query"
    assert view["llm_span_id"] is not None
    assert "kb-001" in str(view["llm_context"])


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("tool_error", {"tool_execution_exception"}),
        ("low_retrieval", {"low_score_retrieval", "missing_context"}),
        ("missing_args", {"missing_tool_arguments", "operation_failed", "tool_execution_exception"}),
        ("empty_response", {"empty_model_response"}),
    ],
)
def test_demo_failure_scenarios_detected(client, demo_agent, scenario, expected):
    trace_id, _ = run_question(demo_agent, SCENARIOS[scenario], scenario)
    issues = client.get(f"/api/v1/traces/{trace_id}/diagnostics").json()["issues"]
    assert {i["issue_type"] for i in issues} == expected
    for issue in issues:
        assert issue["span_id"] and issue["evidence"] and issue["suggestion"]


def test_demo_cli_over_http(live_server, capsys):
    import httpx

    assert main(["--scenario", "calculator", "--fast", "--endpoint", live_server]) == 0
    out = capsys.readouterr().out
    assert "MOCK" in out and "409.5" in out
    traces = httpx.get(f"{live_server}/api/v1/traces", params={"q": "calculator"}).json()
    assert traces["total"] == 1
    trace_id = traces["items"][0]["id"]
    graph = httpx.get(f"{live_server}/api/v1/traces/{trace_id}/graph").json()
    assert len(graph["nodes"]) == traces["items"][0]["span_count"] > 10
