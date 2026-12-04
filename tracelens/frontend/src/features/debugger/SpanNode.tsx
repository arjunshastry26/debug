import { memo } from "react";
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import type { GraphNode } from "@/types/api";
import { statusMeta, typeMeta } from "@/lib/spanMeta";
import { formatDuration } from "@/lib/format";
import { NODE_HEIGHT, NODE_WIDTH } from "./graphModel";

export type Relation = "selected" | "parent" | "child" | "ancestor" | null;

export type SpanNodeData = {
  node: GraphNode;
  relation: Relation;
  collapsed: boolean;
  dimmed: boolean;
  stepCurrent: boolean;
  issueCount: number;
  horizontal: boolean;
  onToggle: (id: string) => void;
};

export type SpanFlowNode = Node<SpanNodeData, "span">;

const RELATION_RING: Record<Exclude<Relation, null>, string> = {
  selected: "0 0 0 2px #7c9cff",
  parent: "0 0 0 1.5px #f59e0b",
  child: "0 0 0 1.5px #2dd4bf",
  ancestor: "0 0 0 1px #f59e0b66",
};

function SpanNodeView({ data }: NodeProps<SpanFlowNode>) {
  const { node, relation, collapsed, dimmed, stepCurrent, issueCount, horizontal, onToggle } = data;
  const type = typeMeta(node.span_type);
  const status = statusMeta(node.status);
  const failed = node.status === "error";
  return (
    <div
      className={`relative flex overflow-hidden rounded-md border bg-panel-2 text-left transition-opacity ${
        node.status === "running" ? "running-pulse" : ""
      }`}
      style={{
        width: NODE_WIDTH,
        height: NODE_HEIGHT,
        opacity: dimmed ? 0.28 : 1,
        borderColor: failed ? "#f87171" : node.status === "interrupted" ? "#fbbf24" : "#2b3343",
        boxShadow: relation ? RELATION_RING[relation] : stepCurrent ? "0 0 0 2px #7c9cff" : undefined,
        background: failed ? "linear-gradient(0deg, #f8717112, #f8717112), #161b25" : undefined,
      }}
    >
      <Handle type="target" position={horizontal ? Position.Left : Position.Top} className="!h-1.5 !w-1.5 !border-0 !bg-line-strong" />
      <div className="w-1 shrink-0" style={{ background: type.color }} />
      <div className="min-w-0 flex-1 px-2 py-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-[9.5px] font-semibold" style={{ color: type.color }}>
            {type.short}
          </span>
          <span className="truncate text-[12px] font-medium text-fg" title={node.name}>
            {node.name}
          </span>
        </div>
        <div className="mt-1 flex items-center gap-2 text-[10.5px]">
          <span className="flex items-center gap-1" style={{ color: status.color }}>
            <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: status.color }} />
            {status.label}
          </span>
          <span className="font-mono text-muted">{formatDuration(node.duration_ms)}</span>
          <span className="truncate text-faint">{type.label}</span>
        </div>
      </div>
      <div className="flex flex-col items-end justify-between py-1 pr-1.5">
        <span className="font-mono text-[9px] text-faint">#{node.order + 1}</span>
        {issueCount > 0 && (
          <span className="rounded bg-err/20 px-1 font-mono text-[9px] text-err" title={`${issueCount} diagnostic issue(s)`}>
            !{issueCount}
          </span>
        )}
        {node.child_count > 0 && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onToggle(node.id);
            }}
            className={`nodrag rounded border px-1 font-mono text-[9.5px] ${
              collapsed && node.has_error_descendant ? "border-err/60 text-err" : "border-line-strong text-muted"
            } hover:text-fg`}
            title={collapsed ? `Expand ${node.descendant_count} nested operations` : "Collapse nested operations"}
          >
            {collapsed ? `+${node.descendant_count}` : "−"}
          </button>
        )}
      </div>
      <Handle type="source" position={horizontal ? Position.Right : Position.Bottom} className="!h-1.5 !w-1.5 !border-0 !bg-line-strong" />
    </div>
  );
}

export const SpanNode = memo(SpanNodeView);
