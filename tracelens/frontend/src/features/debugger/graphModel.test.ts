import { describe, expect, it } from "vitest";
import type { ExecutionGraph, GraphNode, Span } from "@/types/api";
import {
  consumersOf,
  lastCompletedBefore,
  defaultCollapsed,
  findProducers,
  hiddenNodeIds,
  layoutGraph,
  relationsOf,
  visibleGraph,
  visibleRepresentative,
} from "./graphModel";

function node(id: string, parent: string | null, depth: number, child_count = 0, order = 0): GraphNode {
  return {
    id, parent_id: parent, name: id, span_type: "custom", status: "success", duration_ms: 1,
    start_offset_ms: order, depth, order, child_count, descendant_count: child_count,
    has_error_descendant: false, orphan: false,
  };
}

const graph: ExecutionGraph = {
  trace_id: "t",
  nodes: [node("a", null, 0, 2, 0), node("a1", "a", 1, 1, 1), node("a1x", "a1", 2, 0, 2), node("a2", "a", 1, 0, 3), node("b", null, 0, 0, 4)],
  edges: [
    { id: "1", source: "a", target: "a1", kind: "child" },
    { id: "2", source: "a1", target: "a1x", kind: "child" },
    { id: "3", source: "a1", target: "a2", kind: "sequence" },
    { id: "4", source: "a", target: "b", kind: "sequence" },
  ],
  root_ids: ["a", "b"],
  execution_order: ["a", "a1", "a1x", "a2", "b"],
  max_depth: 2,
};

describe("graph visibility", () => {
  it("hides descendants of collapsed nodes and their edges", () => {
    const collapsed = new Set(["a"]);
    expect([...hiddenNodeIds(graph, collapsed)].sort()).toEqual(["a1", "a1x", "a2"]);
    const visible = visibleGraph(graph, collapsed);
    expect(visible.nodes.map((n) => n.id)).toEqual(["a", "b"]);
    expect(visible.edges.map((e) => e.id)).toEqual(["4"]);
  });

  it("maps hidden spans to their nearest visible ancestor", () => {
    const hidden = hiddenNodeIds(graph, new Set(["a1"]));
    expect(visibleRepresentative(graph, hidden, "a1x")).toBe("a1");
    expect(visibleRepresentative(graph, hidden, "a2")).toBe("a2");
  });

  it("collapses deep levels for large graphs only", () => {
    expect(defaultCollapsed(graph).size).toBe(0);
    expect(defaultCollapsed(graph, 3).has("a")).toBe(true);
  });

  it("lays out every node", () => {
    const positions = layoutGraph(graph.nodes, graph.edges);
    expect(positions.size).toBe(5);
    expect(positions.get("a")!.y).toBeLessThan(positions.get("a1")!.y);
  });

  it("computes parent, children and ancestors", () => {
    const rel = relationsOf(graph, "a1");
    expect(rel.parent).toBe("a");
    expect([...rel.children]).toEqual(["a1x"]);
    expect([...relationsOf(graph, "a1x").ancestors].sort()).toEqual(["a", "a1"]);
  });
});

function span(id: string, start: number, extra: Partial<Span> = {}): Span {
  return {
    id, trace_id: "t", parent_span_id: null, sequence: start, name: id, span_type: "custom",
    status: "success", start_time: new Date(start).toISOString(), end_time: null, duration_ms: null,
    input: null, output: null, metadata: null, error: null, llm: null, tool: null, retrieval: null,
    events: [], documents: [], ...extra,
  };
}

describe("data flow", () => {
  const tool = span("tool", 10, { tool: { name: "lookup", result: "Order 1042 shipped on Monday" } });
  const llm = span("llm", 20, { llm: { context: ["tool said: Order 1042 shipped on Monday"] } });
  const final = span("final", 30, { output: "Your order shipped on Monday." });

  it("finds the operation that produced a value", () => {
    expect(findProducers([tool, llm, final], "shipped on monday").map((s) => s.id)).toEqual(["tool", "final"]);
    expect(findProducers([tool], "x")).toEqual([]);
  });

  it("finds later operations consuming an output", () => {
    expect(consumersOf([tool, llm, final], tool).map((s) => s.id)).toEqual(["llm"]);
  });

  it("matches values across JSON escaping", () => {
    const lookup = span("lookup", 10, { tool: { name: "get_order", result: { order_id: "1042", status: "shipped" } } });
    const next = span("prompt", 20, { input: { history: [{ role: "tool", content: '{"order_id": "1042", "status": "shipped"}' }] } });
    expect(consumersOf([lookup, next], lookup).map((s) => s.id)).toEqual(["prompt"]);
  });

  it("picks the last completed operation, not an enclosing one", () => {
    const parent = span("parent", 0, { end_time: new Date(100).toISOString() });
    const done = span("done", 10, { end_time: new Date(20).toISOString() });
    const current = span("current", 30);
    expect(lastCompletedBefore([parent, done, current], current)?.id).toBe("done");
  });
});
