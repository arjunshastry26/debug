"""Execution graph generation from stored spans."""

from __future__ import annotations

import uuid

from tests.conftest import make_span, make_trace


def _graph(client, spans):
    payload = make_trace(spans)
    assert client.post("/api/v1/traces", json=payload).status_code == 201
    res = client.get(f"/api/v1/traces/{payload['trace']['id']}/graph")
    assert res.status_code == 200
    return res.json()


def _edges(graph, kind=None):
    return {(e["source"], e["target"]) for e in graph["edges"] if kind is None or e["kind"] == kind}


def test_linear_top_level_flow(client):
    spans = [
        make_span("user", "user_input", 0, 1),
        make_span("prompt", "prompt_construction", 2, 3),
        make_span("llm", "llm_invocation", 4, 10),
        make_span("final", "final_generation", 11, 12),
    ]
    graph = _graph(client, spans)
    ids = [s["id"] for s in spans]
    assert graph["execution_order"] == ids
    assert graph["root_ids"] == ids
    assert _edges(graph) == {(ids[0], ids[1]), (ids[1], ids[2]), (ids[2], ids[3])}
    assert all(e["kind"] == "sequence" for e in graph["edges"])
    node = graph["nodes"][2]
    assert node["name"] == "llm" and node["duration_ms"] == 6 and node["start_offset_ms"] == 4


def test_nested_children_and_counts(client):
    parent = make_span("agent", "agent_decision", 0, 100)
    c1 = make_span("llm", "llm_invocation", 1, 20, parent=parent["id"])
    c2 = make_span("tool", "tool_execution", 21, 40, parent=parent["id"], status="error",
                   error={"type": "E", "message": "x"})
    grandchild = make_span("sub", "custom", 22, 30, parent=c2["id"])
    after = make_span("final", "final_generation", 101, 110)
    graph = _graph(client, [parent, c1, c2, grandchild, after])
    assert _edges(graph, "child") == {(parent["id"], c1["id"]), (c2["id"], grandchild["id"])}
    assert _edges(graph, "sequence") == {(c1["id"], c2["id"]), (parent["id"], after["id"])}
    nodes = {n["id"]: n for n in graph["nodes"]}
    assert nodes[parent["id"]]["child_count"] == 2
    assert nodes[parent["id"]]["descendant_count"] == 3
    assert nodes[parent["id"]]["has_error_descendant"] is True
    assert nodes[grandchild["id"]]["depth"] == 2
    assert graph["max_depth"] == 2


def test_concurrent_siblings_branch_from_parent(client):
    parent = make_span("fanout", "custom", 0, 100)
    a = make_span("tool_a", "tool_execution", 1, 50, parent=parent["id"])
    b = make_span("tool_b", "tool_execution", 2, 40, parent=parent["id"])
    merge = make_span("merge", "custom", 51, 60, parent=parent["id"])
    graph = _graph(client, [parent, a, b, merge])
    assert _edges(graph, "child") == {(parent["id"], a["id"]), (parent["id"], b["id"])}
    # merge follows the latest sibling that finished before it started
    assert _edges(graph, "sequence") == {(a["id"], merge["id"])}


def test_orphans_become_roots(client):
    orphan = make_span("lost", "custom", 0, 5, parent=str(uuid.uuid4()))
    graph = _graph(client, [orphan])
    assert graph["root_ids"] == [orphan["id"]]
    assert graph["nodes"][0]["orphan"] is True and graph["nodes"][0]["parent_id"] is None


def test_cycles_are_broken():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from app.services.graph import build_graph

    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    a_id, b_id = uuid.uuid4(), uuid.uuid4()
    common = dict(span_type="custom", status="success", start_time=t, end_time=t, duration_ms=0)
    a = SimpleNamespace(id=a_id, parent_span_id=b_id, name="a", sequence=1, **common)
    b = SimpleNamespace(id=b_id, parent_span_id=a_id, name="b", sequence=2, **common)
    graph = build_graph(uuid.uuid4(), [a, b])
    assert len(graph.nodes) == 2
    assert graph.root_ids  # at least one span was detached to break the cycle


def test_empty_trace_graph():
    from app.services.graph import build_graph

    graph = build_graph(uuid.uuid4(), [])
    assert graph.nodes == [] and graph.edges == []
