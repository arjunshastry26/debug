import { useEffect, useMemo, useRef } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
} from "@xyflow/react";
import type { ExecutionGraph as Graph } from "@/types/api";
import { typeMeta } from "@/lib/spanMeta";
import {
  NODE_HEIGHT,
  NODE_WIDTH,
  hiddenNodeIds,
  layoutGraph,
  relationsOf,
  visibleGraph,
  visibleRepresentative,
  type Direction,
} from "./graphModel";
import { SpanNode, type Relation, type SpanFlowNode } from "./SpanNode";

const nodeTypes = { span: SpanNode };

export interface ExecutionGraphProps {
  graph: Graph;
  selectedId: string | null;
  onSelect: (id: string) => void;
  collapsed: Set<string>;
  onToggleCollapse: (id: string) => void;
  direction: Direction;
  stepMode: boolean;
  issuesBySpan: Map<string, number>;
}

function GraphCanvas(props: ExecutionGraphProps) {
  const { graph, selectedId, onSelect, collapsed, onToggleCollapse, direction, stepMode, issuesBySpan } = props;
  const flow = useReactFlow();
  const clickedRef = useRef(false);

  const hidden = useMemo(() => hiddenNodeIds(graph, collapsed), [graph, collapsed]);
  const visible = useMemo(() => visibleGraph(graph, collapsed), [graph, collapsed]);
  const positions = useMemo(() => layoutGraph(visible.nodes, visible.edges, direction), [visible, direction]);
  const shownSelected = selectedId ? visibleRepresentative(graph, hidden, selectedId) : null;
  const relations = useMemo(() => relationsOf(graph, selectedId), [graph, selectedId]);
  const selectedOrder = useMemo(
    () => graph.nodes.find((n) => n.id === selectedId)?.order ?? -1,
    [graph, selectedId],
  );

  const nodes: SpanFlowNode[] = useMemo(
    () =>
      visible.nodes.map((n) => {
        let relation: Relation = null;
        if (n.id === shownSelected) relation = "selected";
        else if (n.id === relations.parent) relation = "parent";
        else if (relations.children.has(n.id)) relation = "child";
        else if (relations.ancestors.has(n.id)) relation = "ancestor";
        return {
          id: n.id,
          type: "span" as const,
          position: positions.get(n.id) ?? { x: 0, y: 0 },
          width: NODE_WIDTH,
          height: NODE_HEIGHT,
          selectable: true,
          draggable: false,
          data: {
            node: n,
            relation,
            collapsed: collapsed.has(n.id),
            dimmed: stepMode && selectedOrder >= 0 && n.order > selectedOrder && !relations.ancestors.has(n.id),
            stepCurrent: false,
            issueCount: issuesBySpan.get(n.id) ?? 0,
            horizontal: direction === "LR",
            onToggle: onToggleCollapse,
          },
        };
      }),
    [visible, positions, shownSelected, relations, collapsed, stepMode, selectedOrder, issuesBySpan, direction, onToggleCollapse],
  );

  const edges: Edge[] = useMemo(
    () =>
      visible.edges.map((e) => {
        const touching = e.source === shownSelected || e.target === shownSelected;
        const color = touching ? "#7c9cff" : e.kind === "child" ? "#3b4457" : "#4a556b";
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: "smoothstep",
          animated: touching,
          style: {
            stroke: color,
            strokeWidth: touching ? 1.8 : 1.2,
            strokeDasharray: e.kind === "child" ? "4 3" : undefined,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
          label: undefined,
        };
      }),
    [visible, shownSelected],
  );

  // Refit when the shape of the graph changes.
  const shapeKey = `${visible.nodes.length}:${direction}`;
  useEffect(() => {
    const id = window.setTimeout(() => flow.fitView({ padding: 0.15, maxZoom: 1.1, duration: 150 }), 30);
    return () => window.clearTimeout(id);
  }, [shapeKey, flow]);

  // Pan to the selected node when it was selected elsewhere (tree, timeline, keyboard).
  useEffect(() => {
    if (!shownSelected) return;
    if (clickedRef.current) {
      clickedRef.current = false;
      return;
    }
    const p = positions.get(shownSelected);
    if (!p) return;
    flow.setCenter(p.x + NODE_WIDTH / 2, p.y + NODE_HEIGHT / 2, { zoom: Math.max(flow.getZoom(), 0.7), duration: 200 });
  }, [shownSelected, positions, flow]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodeClick={(_, node) => {
        clickedRef.current = true;
        onSelect(node.id);
      }}
      nodesDraggable={false}
      nodesConnectable={false}
      minZoom={0.1}
      maxZoom={2}
      proOptions={{ hideAttribution: true }}
      colorMode="dark"
    >
      <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#232a37" />
      <Controls showInteractive={false} position="bottom-left" />
      <MiniMap
        pannable
        zoomable
        position="bottom-right"
        maskColor="rgba(11,14,20,0.7)"
        nodeColor={(n) => {
          const data = (n as SpanFlowNode).data;
          return data.node.status === "error" ? "#f87171" : typeMeta(data.node.span_type).color;
        }}
        style={{ width: 150, height: 100 }}
      />
    </ReactFlow>
  );
}

export function ExecutionGraph(props: ExecutionGraphProps) {
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  );
}
