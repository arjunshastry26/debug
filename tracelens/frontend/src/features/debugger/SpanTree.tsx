import { useMemo, useState } from "react";
import type { ExecutionGraph, GraphNode } from "@/types/api";
import { StatusDot } from "@/components/Badges";
import { typeMeta } from "@/lib/spanMeta";
import { formatDuration } from "@/lib/format";

/** Hierarchical span tree (parent/child), children in execution order. */
export function SpanTree({
  graph,
  selectedId,
  onSelect,
  issuesBySpan,
}: {
  graph: ExecutionGraph;
  selectedId: string | null;
  onSelect: (id: string) => void;
  issuesBySpan: Map<string, number>;
}) {
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const children = useMemo(() => {
    const map = new Map<string | null, GraphNode[]>();
    for (const n of [...graph.nodes].sort((a, b) => a.order - b.order)) {
      const key = n.parent_id;
      map.set(key, [...(map.get(key) ?? []), n]);
    }
    return map;
  }, [graph]);

  const rows: { node: GraphNode; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const node of children.get(parent) ?? []) {
      rows.push({ node, depth });
      if (!closed.has(node.id)) walk(node.id, depth + 1);
    }
  };
  walk(null, 0);

  const toggle = (id: string) =>
    setClosed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="py-1">
      {rows.map(({ node, depth }) => {
        const meta = typeMeta(node.span_type);
        const issues = issuesBySpan.get(node.id) ?? 0;
        return (
          <div
            key={node.id}
            onClick={() => onSelect(node.id)}
            className={`group flex h-[26px] cursor-pointer items-center gap-1.5 pr-2 text-[12px] ${
              node.id === selectedId ? "bg-accent/15 text-fg" : "text-fg/90 hover:bg-panel-2"
            }`}
            style={{ paddingLeft: 6 + depth * 14 }}
          >
            {node.child_count > 0 ? (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  toggle(node.id);
                }}
                className="w-3 text-[9px] text-faint hover:text-fg"
              >
                {closed.has(node.id) ? "▸" : "▾"}
              </button>
            ) : (
              <span className="w-3" />
            )}
            <StatusDot status={node.status} />
            <span className="w-7 shrink-0 font-mono text-[9.5px] font-semibold" style={{ color: meta.color }}>
              {meta.short}
            </span>
            <span className="truncate" title={node.name}>
              {node.name}
            </span>
            {issues > 0 && <span className="font-mono text-[9.5px] text-err">!{issues}</span>}
            <span className="ml-auto shrink-0 font-mono text-[10.5px] text-faint">{formatDuration(node.duration_ms)}</span>
          </div>
        );
      })}
    </div>
  );
}
