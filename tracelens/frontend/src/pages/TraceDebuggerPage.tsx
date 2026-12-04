import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useDiagnostics, useGraph, useSpans, useTrace } from "@/hooks/queries";
import { useTraceStream } from "@/hooks/useTraceStream";
import { ModeBadge, StatusBadge } from "@/components/Badges";
import { CopyButton } from "@/components/CopyButton";
import { Empty, ErrorState, Loading } from "@/components/States";
import { Tabs } from "@/components/Tabs";
import { ValueBlock } from "@/components/JsonView";
import { formatDuration, formatTime } from "@/lib/format";
import { ExecutionGraph } from "@/features/debugger/ExecutionGraph";
import { SpanTree } from "@/features/debugger/SpanTree";
import { Timeline } from "@/features/debugger/Timeline";
import { SpanInspector } from "@/features/debugger/SpanInspector";
import { DiagnosticsPanel } from "@/features/debugger/DiagnosticsPanel";
import { TraceList } from "@/features/traces/TraceList";
import { defaultCollapsed, orderedSpans, relationsOf, type Direction } from "@/features/debugger/graphModel";

export function TraceDebuggerPage() {
  const { traceId } = useParams();
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("span");
  // Latest selection, updated synchronously so rapid keyboard stepping never reads a stale value.
  const selectedRef = useRef<string | null>(selectedId);
  useEffect(() => {
    selectedRef.current = selectedId;
  }, [selectedId]);

  const trace = useTrace(traceId);
  const spans = useSpans(traceId);
  const graph = useGraph(traceId);
  const diagnostics = useDiagnostics(traceId);

  const [liveEnabled, setLiveEnabled] = useState(true);
  const isRunning = trace.data?.status === "running";
  const stream = useTraceStream(traceId, liveEnabled && isRunning);

  const [leftTab, setLeftTab] = useState("spans");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [collapseInit, setCollapseInit] = useState<string | null>(null);
  const [direction, setDirection] = useState<Direction>("TB");
  const [stepMode, setStepMode] = useState(false);
  const [showTimeline, setShowTimeline] = useState(true);

  const ordered = useMemo(() => orderedSpans(graph.data, spans.data), [graph.data, spans.data]);
  const spanById = useMemo(() => new Map(ordered.map((s) => [s.id, s])), [ordered]);
  const depthOf = useMemo(() => new Map(graph.data?.nodes.map((n) => [n.id, n.depth]) ?? []), [graph.data]);
  const issuesBySpan = useMemo(() => {
    const map = new Map<string, number>();
    for (const issue of diagnostics.data?.issues ?? []) {
      if (issue.span_id) map.set(issue.span_id, (map.get(issue.span_id) ?? 0) + 1);
    }
    return map;
  }, [diagnostics.data]);

  // Initial collapse state once per trace.
  useEffect(() => {
    if (graph.data && collapseInit !== traceId) {
      setCollapsed(defaultCollapsed(graph.data));
      setCollapseInit(traceId ?? null);
    }
  }, [graph.data, traceId, collapseInit]);

  const select = useCallback(
    (id: string) => {
      selectedRef.current = id;
      const next = new URLSearchParams(params);
      next.set("span", id);
      setParams(next, { replace: true });
      // Expand collapsed ancestors so the selection is visible in the graph.
      if (graph.data) {
        const { ancestors } = relationsOf(graph.data, id);
        setCollapsed((prev) => {
          if (![...ancestors].some((a) => prev.has(a))) return prev;
          const copy = new Set(prev);
          ancestors.forEach((a) => copy.delete(a));
          return copy;
        });
      }
    },
    [params, setParams, graph.data],
  );

  // Default selection: first failed span, else the first span.
  useEffect(() => {
    if (!selectedId && ordered.length) {
      const failed = ordered.find((s) => s.status === "error");
      select((failed ?? ordered[0]).id);
    }
  }, [selectedId, ordered, select]);

  // Keyboard stepping.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      const current = selectedRef.current;
      const index = ordered.findIndex((s) => s.id === current);
      if ((e.key === "ArrowRight" || e.key === "j") && index < ordered.length - 1) {
        select(ordered[index + 1].id);
        e.preventDefault();
      } else if ((e.key === "ArrowLeft" || e.key === "k") && index > 0) {
        select(ordered[index - 1].id);
        e.preventDefault();
      } else if (e.key === "u" && current) {
        const parent = spanById.get(current)?.parent_span_id;
        if (parent) select(parent);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [ordered, select, spanById]);

  const toggleCollapse = useCallback((id: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  if (trace.error) return <ErrorState error={trace.error} />;
  if (trace.isLoading || !trace.data) return <Loading />;

  const t = trace.data;
  const selected = selectedId ? spanById.get(selectedId) : undefined;
  const issues = diagnostics.data?.issues ?? [];
  const errorIssues = diagnostics.data?.error_count ?? 0;
  const hasRetrieval = ordered.some((s) => s.span_type === "retrieval");

  return (
    <div className="flex h-full flex-col">
      {/* header */}
      <header className="flex items-center gap-3 border-b border-line bg-panel px-3 py-2">
        <Link to="/traces" className="text-[12px] text-muted hover:text-fg">
          Traces /
        </Link>
        <h1 className="truncate text-[14px] font-semibold">{t.name}</h1>
        <StatusBadge status={t.status} />
        <ModeBadge mode={t.execution_mode} />
        <span className="font-mono text-[11px] text-muted" title={t.id}>
          {t.id.slice(0, 8)}
        </span>
        <CopyButton value={t.id} label="Copy ID" />
        <div className="ml-2 flex gap-3 text-[11.5px] text-muted">
          <span>{t.application}</span>
          <span>{formatTime(t.start_time)}</span>
          <span className="font-mono">{formatDuration(t.duration_ms)}</span>
          <span>{t.span_count} spans</span>
          {t.error_count > 0 && <span className="text-err">{t.error_count} failed</span>}
        </div>
        <div className="ml-auto flex items-center gap-2">
          {isRunning && (
            <button
              onClick={() => setLiveEnabled((v) => !v)}
              className={`flex items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] ${
                stream.state === "live" ? "border-run/50 text-run" : "border-line text-muted"
              }`}
              title="Live trace streaming (Server-Sent Events)"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${stream.state === "live" ? "running-pulse bg-run" : "bg-faint"}`} />
              {liveEnabled ? (stream.state === "live" ? `LIVE · ${stream.updates} updates` : stream.state) : "paused"}
            </button>
          )}
          {hasRetrieval && (
            <Link to={`/rag/${t.id}`} className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-fg">
              RAG inspector
            </Link>
          )}
          <button
            onClick={() => setDirection((d) => (d === "TB" ? "LR" : "TB"))}
            className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-fg"
            title="Toggle graph direction"
          >
            {direction === "TB" ? "↓ vertical" : "→ horizontal"}
          </button>
          <button
            onClick={() => setCollapsed(new Set())}
            className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-fg"
          >
            Expand all
          </button>
          <button
            onClick={() =>
              setCollapsed(new Set(graph.data?.nodes.filter((n) => n.child_count > 0).map((n) => n.id) ?? []))
            }
            className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-fg"
          >
            Collapse all
          </button>
          <button
            onClick={() => setShowTimeline((v) => !v)}
            className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-fg"
          >
            {showTimeline ? "Hide timeline" : "Show timeline"}
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* left: navigation */}
        <aside className="flex w-[290px] shrink-0 flex-col border-r border-line bg-panel">
          <Tabs
            tabs={[
              { id: "spans", label: "Span tree" },
              {
                id: "issues",
                label: "Issues",
                badge: issues.length ? (
                  <span
                    className={`rounded px-1 text-[10px] ${errorIssues ? "bg-err/20 text-err" : "bg-warn/20 text-warn"}`}
                  >
                    {issues.length}
                  </span>
                ) : null,
              },
              { id: "traces", label: "Traces" },
              { id: "trace", label: "I/O" },
            ]}
            active={leftTab}
            onChange={setLeftTab}
            size="xs"
          />
          <div className="min-h-0 flex-1 overflow-y-auto">
            {leftTab === "spans" && graph.data && (
              <SpanTree graph={graph.data} selectedId={selectedId} onSelect={select} issuesBySpan={issuesBySpan} />
            )}
            {leftTab === "issues" && <DiagnosticsPanel issues={issues} onSelectSpan={select} selectedId={selectedId} />}
            {leftTab === "traces" && <TraceList activeId={t.id} />}
            {leftTab === "trace" && (
              <div className="space-y-2 p-2">
                <ValueBlock title="Trace input" value={t.input} asText />
                <ValueBlock title="Trace output" value={t.output} asText />
                <ValueBlock title="Trace metadata" value={t.metadata} defaultOpen={false} />
              </div>
            )}
          </div>
        </aside>

        {/* center: graph + timeline */}
        <section className="flex min-w-0 flex-1 flex-col">
          <div className="relative min-h-0 flex-1 bg-bg">
            {graph.error && <ErrorState error={graph.error} />}
            {graph.data && graph.data.nodes.length === 0 && (
              <Empty title="No spans recorded yet">
                {isRunning ? "Waiting for the application to report spans…" : "This trace has no spans."}
              </Empty>
            )}
            {graph.data && graph.data.nodes.length > 0 && (
              <ExecutionGraph
                graph={graph.data}
                selectedId={selectedId}
                onSelect={select}
                collapsed={collapsed}
                onToggleCollapse={toggleCollapse}
                direction={direction}
                stepMode={stepMode}
                issuesBySpan={issuesBySpan}
              />
            )}
            <div className="pointer-events-none absolute left-3 top-2 flex gap-3 rounded bg-panel/80 px-2 py-1 text-[10.5px] text-muted">
              <span>
                <span className="mr-1 inline-block h-0 w-4 border-t border-[#4a556b] align-middle" />
                execution sequence
              </span>
              <span>
                <span className="mr-1 inline-block h-0 w-4 border-t border-dashed border-[#5b6478] align-middle" />
                parent → child
              </span>
              <span className="text-[#f59e0b]">■ parent</span>
              <span className="text-[#2dd4bf]">■ children</span>
            </div>
          </div>
          {showTimeline && (
            <div className="h-[230px] shrink-0 border-t border-line bg-panel">
              <Timeline
                spans={ordered}
                depthOf={depthOf}
                selectedId={selectedId}
                onSelect={select}
                stepMode={stepMode}
                onToggleStepMode={() => setStepMode((v) => !v)}
              />
            </div>
          )}
        </section>

        {/* right: inspector */}
        <aside className="w-[460px] shrink-0 border-l border-line bg-panel">
          {selected ? (
            <SpanInspector span={selected} trace={t} spans={ordered} issues={issues} onSelect={select} />
          ) : (
            <Empty title="Select an operation">Click a node in the graph, the tree or the timeline.</Empty>
          )}
        </aside>
      </div>
    </div>
  );
}
