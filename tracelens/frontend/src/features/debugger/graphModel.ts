// Pure functions that turn the backend execution graph into what React Flow renders.
import dagre from "@dagrejs/dagre";
import type { ExecutionGraph, GraphEdge, GraphNode, Span } from "@/types/api";
import { toText } from "@/lib/format";

export const NODE_WIDTH = 232;
export const NODE_HEIGHT = 62;

/** Ids of nodes hidden because an ancestor is collapsed. */
export function hiddenNodeIds(graph: ExecutionGraph, collapsed: Set<string>): Set<string> {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const hidden = new Set<string>();
  for (const node of graph.nodes) {
    let parent = node.parent_id;
    let guard = 0;
    while (parent && guard++ < 10_000) {
      if (collapsed.has(parent)) {
        hidden.add(node.id);
        break;
      }
      parent = byId.get(parent)?.parent_id ?? null;
    }
  }
  return hidden;
}

export function visibleGraph(
  graph: ExecutionGraph,
  collapsed: Set<string>,
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const hidden = hiddenNodeIds(graph, collapsed);
  const nodes = graph.nodes.filter((n) => !hidden.has(n.id));
  const edges = graph.edges.filter((e) => !hidden.has(e.source) && !hidden.has(e.target));
  return { nodes, edges };
}

/** Collapse deep subtrees by default for large traces so the overview stays readable. */
export function defaultCollapsed(graph: ExecutionGraph, maxVisible = 80): Set<string> {
  if (graph.nodes.length <= maxVisible) return new Set();
  const collapsed = new Set<string>();
  for (const depth of [2, 1, 0]) {
    collapsed.clear();
    for (const n of graph.nodes) if (n.depth >= depth && n.child_count > 0) collapsed.add(n.id);
    if (visibleGraph(graph, collapsed).nodes.length <= maxVisible) break;
  }
  return collapsed;
}

export type Direction = "TB" | "LR";

export function layoutGraph(
  nodes: GraphNode[],
  edges: GraphEdge[],
  direction: Direction = "TB",
): Map<string, { x: number; y: number }> {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: direction, nodesep: 28, ranksep: 42, marginx: 20, marginy: 20 });
  g.setDefaultEdgeLabel(() => ({}));
  for (const node of nodes) g.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  for (const edge of edges) g.setEdge(edge.source, edge.target);
  dagre.layout(g);
  const positions = new Map<string, { x: number; y: number }>();
  for (const node of nodes) {
    const p = g.node(node.id);
    positions.set(node.id, { x: p.x - NODE_WIDTH / 2, y: p.y - NODE_HEIGHT / 2 });
  }
  return positions;
}

export interface Relations {
  parent: string | null;
  children: Set<string>;
  ancestors: Set<string>;
}

export function relationsOf(graph: ExecutionGraph, selected: string | null): Relations {
  const out: Relations = { parent: null, children: new Set(), ancestors: new Set() };
  if (!selected) return out;
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const node = byId.get(selected);
  if (!node) return out;
  out.parent = node.parent_id;
  for (const n of graph.nodes) if (n.parent_id === selected) out.children.add(n.id);
  let p = node.parent_id;
  let guard = 0;
  while (p && guard++ < 10_000) {
    out.ancestors.add(p);
    p = byId.get(p)?.parent_id ?? null;
  }
  return out;
}

/** The visible node that represents ``id`` (itself or its nearest visible ancestor). */
export function visibleRepresentative(graph: ExecutionGraph, hidden: Set<string>, id: string): string {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  let current: string | null = id;
  let guard = 0;
  while (current && hidden.has(current) && guard++ < 10_000) current = byId.get(current)?.parent_id ?? null;
  return current ?? id;
}

// ---------------------------------------------------------------- data flow

/** Lowercase alphanumeric tokens only, so JSON escaping/quoting differences don't matter. */
export function normalized(value: unknown): string {
  return toText(value)
    .toLowerCase()
    .replace(/[^\p{L}\p{N}.]+/gu, " ")
    .trim();
}

/** Spans whose recorded output contains ``text`` (earliest first = the producer). */
export function findProducers(spans: Span[], text: string): Span[] {
  const needle = normalized(text);
  if (needle.length < 2) return [];
  return spans.filter((s) => {
    const haystack = normalized([s.output, s.llm?.response_text, s.llm?.tool_calls, s.tool?.result]);
    return haystack.includes(needle);
  });
}

function outputKey(span: Span): string | null {
  const candidates = [span.tool?.result, span.llm?.response_text, span.output];
  for (const c of candidates) {
    const text = normalized(c);
    if (text.length >= 4) return text.slice(0, 80);
  }
  return null;
}

/** Later spans whose inputs contain (a prefix of) this span's output. */
export function consumersOf(spans: Span[], span: Span): Span[] {
  const key = outputKey(span);
  if (!key) return [];
  const start = new Date(span.start_time).getTime();
  return spans.filter((s) => {
    if (s.id === span.id || s.parent_span_id === span.id) return false;
    if (new Date(s.start_time).getTime() < start) return false;
    const haystack = normalized([s.input, s.llm?.context, s.llm?.messages, s.llm?.user_prompt, s.tool?.arguments]);
    return haystack.includes(key);
  });
}

/** The most recent operation that had finished when ``span`` started (excluding its ancestors). */
export function lastCompletedBefore(spans: Span[], span: Span): Span | null {
  const start = new Date(span.start_time).getTime();
  let best: Span | null = null;
  let bestEnd = -Infinity;
  for (const s of spans) {
    if (s.id === span.id || !s.end_time) continue;
    const end = new Date(s.end_time).getTime();
    if (end <= start && end >= bestEnd) {
      best = s;
      bestEnd = end;
    }
  }
  return best;
}

/** Execution-ordered span list, as recorded by the backend graph. */
export function orderedSpans(graph: ExecutionGraph | undefined, spans: Span[] | undefined): Span[] {
  if (!spans) return [];
  if (!graph) return spans;
  const byId = new Map(spans.map((s) => [s.id, s]));
  return graph.execution_order.map((id) => byId.get(id)).filter((s): s is Span => !!s);
}
