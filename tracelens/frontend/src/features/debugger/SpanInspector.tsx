import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { DiagnosticIssue, Span, TraceDetail } from "@/types/api";
import { StatusBadge, TypeBadge } from "@/components/Badges";
import { CopyButton } from "@/components/CopyButton";
import { JsonView, ValueBlock } from "@/components/JsonView";
import { Tabs } from "@/components/Tabs";
import { formatClock, formatDuration, isEmptyValue, shortId } from "@/lib/format";
import { typeMeta } from "@/lib/spanMeta";
import { IssueCard } from "./DiagnosticsPanel";
import { consumersOf, lastCompletedBefore } from "./graphModel";

interface Props {
  span: Span;
  trace: TraceDetail;
  spans: Span[]; // execution order
  issues: DiagnosticIssue[];
  onSelect: (id: string) => void;
}

function SpanLink({ span, onSelect, prefix }: { span: Span; onSelect: (id: string) => void; prefix?: string }) {
  return (
    <button
      type="button"
      onClick={() => onSelect(span.id)}
      className="inline-flex max-w-full items-center gap-1 truncate rounded border border-line px-1.5 py-0.5 text-[11px] hover:border-accent hover:text-accent"
      title={`${span.name} (${span.span_type})`}
    >
      {prefix && <span className="text-faint">{prefix}</span>}
      <span className="font-mono text-[9px]" style={{ color: typeMeta(span.span_type).color }}>
        {typeMeta(span.span_type).short}
      </span>
      <span className="truncate">{span.name}</span>
    </button>
  );
}

function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[130px_1fr] gap-x-3 gap-y-1 text-[12px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words font-mono text-[11.5px]">{v ?? <span className="text-faint">—</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SpanInspector({ span, trace, spans, issues, onSelect }: Props) {
  const index = spans.findIndex((s) => s.id === span.id);
  const prev = index > 0 ? spans[index - 1] : null;
  const next = index >= 0 && index < spans.length - 1 ? spans[index + 1] : null;
  const parent = spans.find((s) => s.id === span.parent_span_id) ?? null;
  const children = spans.filter((s) => s.parent_span_id === span.id);
  const spanIssues = issues.filter((i) => i.span_id === span.id);
  const hasRetrieval = !!span.retrieval || span.documents.length > 0;

  const tabs = [
    { id: "input", label: "Input" },
    { id: "output", label: "Output" },
    { id: "llm", label: "LLM", hidden: !span.llm },
    { id: "tool", label: "Tool", hidden: !span.tool },
    { id: "retrieval", label: "Retrieval", hidden: !hasRetrieval },
    { id: "metadata", label: "Metadata" },
    {
      id: "events",
      label: "Events",
      badge: span.events.length ? <span className="text-[10px] text-faint">{span.events.length}</span> : null,
    },
    {
      id: "errors",
      label: "Errors",
      badge:
        span.error || spanIssues.length ? (
          <span className="rounded bg-err/20 px-1 text-[10px] text-err">{(span.error ? 1 : 0) + spanIssues.length}</span>
        ) : null,
    },
    { id: "compare", label: "Compare" },
    { id: "state", label: "State" },
  ];
  const defaultTab = span.status === "error" ? "errors" : span.llm ? "llm" : span.tool ? "tool" : hasRetrieval ? "retrieval" : "input";
  const [tab, setTab] = useState(defaultTab);
  const [pinnedTab, setPinnedTab] = useState<string | null>(null);
  useEffect(() => {
    const available = tabs.filter((t) => !t.hidden).map((t) => t.id);
    setTab(pinnedTab && available.includes(pinnedTab) ? pinnedTab : defaultTab);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [span.id]);

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-line px-3 py-2.5">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <div className="truncate text-[14px] font-semibold" title={span.name}>
              {span.name}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <TypeBadge type={span.span_type} />
              <StatusBadge status={span.status} />
              <span className="font-mono text-[11px] text-muted">{formatDuration(span.duration_ms)}</span>
              <span className="font-mono text-[11px] text-faint">
                step {index + 1}/{spans.length}
              </span>
              {span.llm?.is_mock && (
                <span className="rounded border border-warn/40 px-1 font-mono text-[10px] uppercase text-warn">mock model</span>
              )}
            </div>
          </div>
          <div className="flex shrink-0 gap-1">
            <button
              disabled={!prev}
              onClick={() => prev && onSelect(prev.id)}
              className="h-6 rounded border border-line px-1.5 text-[11px] text-muted hover:text-fg disabled:opacity-30"
              title="Previous operation"
            >
              ◀
            </button>
            <button
              disabled={!next}
              onClick={() => next && onSelect(next.id)}
              className="h-6 rounded border border-line px-1.5 text-[11px] text-muted hover:text-fg disabled:opacity-30"
              title="Next operation"
            >
              ▶
            </button>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-faint">parent</span>
          {parent ? <SpanLink span={parent} onSelect={onSelect} /> : <span className="text-faint">— (top level)</span>}
          {children.length > 0 && <span className="ml-1 text-faint">children</span>}
          {children.slice(0, 6).map((c) => (
            <SpanLink key={c.id} span={c} onSelect={onSelect} />
          ))}
          {children.length > 6 && <span className="text-faint">+{children.length - 6}</span>}
        </div>
      </div>
      <Tabs
        tabs={tabs}
        active={tab}
        onChange={(t) => {
          setTab(t);
          setPinnedTab(t);
        }}
        size="xs"
      />
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2.5">
        {tab === "input" && <ValueBlock title="Input" value={span.input} asText />}
        {tab === "output" && <ValueBlock title="Output" value={span.output} asText />}
        {tab === "llm" && span.llm && <LLMTab span={span} />}
        {tab === "tool" && span.tool && <ToolTab span={span} spans={spans} onSelect={onSelect} />}
        {tab === "retrieval" && <RetrievalTab span={span} traceId={trace.id} />}
        {tab === "metadata" && <MetadataTab span={span} />}
        {tab === "events" && <EventsTab span={span} />}
        {tab === "errors" && <ErrorsTab span={span} issues={spanIssues} onSelect={onSelect} />}
        {tab === "compare" && (
          <CompareTab span={span} prev={lastCompletedBefore(spans, span)} parent={parent} spans={spans} onSelect={onSelect} />
        )}
        {tab === "state" && <StateTab span={span} spans={spans} index={index} trace={trace} onSelect={onSelect} />}
      </div>
    </div>
  );
}

function LLMTab({ span }: { span: Span }) {
  const llm = span.llm!;
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5">
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">Model configuration</div>
        <KV
          rows={[
            ["model", llm.model],
            ["provider", llm.provider],
            ["execution", llm.is_mock ? <span className="text-warn">deterministic mock</span> : "real model call"],
            [
              "token usage",
              llm.token_usage ? Object.entries(llm.token_usage).map(([k, v]) => `${k}=${String(v)}`).join("  ") : null,
            ],
          ]}
        />
        {llm.parameters && !isEmptyValue(llm.parameters) && (
          <div className="mt-2">
            <JsonView value={llm.parameters} collapseDepth={1} />
          </div>
        )}
      </section>
      <ValueBlock title="System prompt" value={llm.system_prompt} asText />
      <ValueBlock title="User prompt" value={llm.user_prompt} asText />
      <ValueBlock title="Context supplied to the model" value={llm.context} asText />
      {llm.tool_calls && llm.tool_calls.length > 0 && (
        <section className="rounded border border-line bg-panel-2">
          <header className="flex items-center border-b border-line/60 px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
            Tool calls ({llm.tool_calls.length})
            <span className="ml-auto">
              <CopyButton value={llm.tool_calls} />
            </span>
          </header>
          <div className="space-y-2 p-2.5">
            {llm.tool_calls.map((call, i) => (
              <div key={call.id ?? i} className="rounded border border-line/70 p-2">
                <div className="flex items-center gap-2 text-[12px]">
                  <span className="font-mono font-semibold text-[#2dd4bf]">{call.name}</span>
                  {call.id && <span className="font-mono text-[10px] text-faint">{call.id}</span>}
                </div>
                <div className="mt-1">
                  <JsonView value={call.arguments ?? null} />
                </div>
                {call.raw_arguments && (
                  <div className="mt-1 font-mono text-[11px] text-muted">raw: {call.raw_arguments}</div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
      <ValueBlock title="Response text" value={llm.response_text} asText emptyText={llm.tool_calls?.length ? "none (tool calls only)" : "empty"} tone={!llm.response_text && !llm.tool_calls?.length && span.status === "success" ? "err" : undefined} />
      {!isEmptyValue(llm.structured_output) && <ValueBlock title="Structured response" value={llm.structured_output} />}
      {llm.output_schema && <ValueBlock title="Expected output schema" value={llm.output_schema} defaultOpen={false} />}
      <ValueBlock title="Messages sent" value={llm.messages} defaultOpen={false} />
      <ValueBlock title="Tools offered to the model" value={llm.available_tools} defaultOpen={false} />
      <ValueBlock title="Raw model response" value={llm.raw_response} defaultOpen={false} />
      <ValueBlock title="Provider response metadata" value={llm.response_metadata} defaultOpen={false} />
    </>
  );
}

function ToolTab({ span, spans, onSelect }: { span: Span; spans: Span[]; onSelect: (id: string) => void }) {
  const tool = span.tool!;
  const producer = useMemo(() => {
    const start = new Date(span.start_time).getTime();
    let best: Span | null = null;
    for (const s of spans) {
      if (new Date(s.start_time).getTime() > start || !s.llm?.tool_calls) continue;
      if (s.llm.tool_calls.some((c) => (tool.tool_call_id ? c.id === tool.tool_call_id : c.name === tool.name))) best = s;
    }
    return best;
  }, [span, spans, tool]);
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5">
        <KV
          rows={[
            ["tool", <span className="text-[#2dd4bf]">{tool.name}</span>],
            ["execution status", tool.status ?? span.status],
            ["tool call id", tool.tool_call_id],
            ["requested by", producer ? <SpanLink span={producer} onSelect={onSelect} /> : null],
          ]}
        />
      </section>
      <ValueBlock title="Arguments" value={tool.arguments} />
      <ValueBlock title="Result" value={tool.result} asText tone={span.status === "error" ? "err" : undefined} emptyText={span.status === "error" ? "no result (failed)" : "Not recorded"} />
      {span.error && <ValueBlock title="Exception" value={`${span.error.type}: ${span.error.message}`} asText tone="err" />}
      {tool.args_schema && <ValueBlock title="Argument schema" value={tool.args_schema} defaultOpen={false} />}
    </>
  );
}

function RetrievalTab({ span, traceId }: { span: Span; traceId: string }) {
  const r = span.retrieval ?? {};
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5">
        <KV
          rows={[
            ["query", r.query],
            ["search query", r.search_query],
            ["top_k", r.top_k],
            ["score threshold", r.score_threshold],
            ["embedding model", r.embedding_model],
            ["vector store", r.vector_store],
          ]}
        />
        <Link to={`/rag/${traceId}?span=${span.id}`} className="mt-2 inline-block text-[11.5px] text-accent hover:underline">
          Open in RAG inspector →
        </Link>
      </section>
      <section className="rounded border border-line bg-panel-2">
        <header className="border-b border-line/60 px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Retrieved documents ({span.documents.length})
        </header>
        {span.documents.length === 0 && <div className="p-2.5 text-[12px] text-warn">No documents were retrieved.</div>}
        {span.documents.map((d) => (
          <div key={d.id} className="border-b border-line/50 px-2.5 py-2 last:border-0">
            <div className="flex items-center gap-2 text-[11.5px]">
              <span className="font-mono text-faint">#{d.rank + 1}</span>
              <span className="font-mono">{d.document_id}</span>
              {d.score !== null && <span className="font-mono text-muted">score {d.score.toFixed(3)}</span>}
              {d.used_in_context === true && <span className="text-ok">in context</span>}
              {d.used_in_context === false && <span className="text-warn">not in context</span>}
            </div>
            <div className="mt-1 whitespace-pre-wrap text-[12px] text-fg/90">
              {d.content || <span className="text-warn">empty content</span>}
            </div>
          </div>
        ))}
      </section>
    </>
  );
}

function MetadataTab({ span }: { span: Span }) {
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5">
        <KV
          rows={[
            ["span id", <span className="flex items-center gap-1.5">{span.id} <CopyButton value={span.id} /></span>],
            ["trace id", span.trace_id],
            ["parent span id", span.parent_span_id],
            ["operation type", span.span_type],
            ["status", span.status],
            ["sequence", span.sequence],
            ["start", formatClock(span.start_time)],
            ["end", formatClock(span.end_time)],
            ["duration", formatDuration(span.duration_ms)],
            ["model", span.llm?.model],
            ["provider", span.llm?.provider],
          ]}
        />
      </section>
      <ValueBlock title="Attributes" value={span.metadata} />
    </>
  );
}

function EventsTab({ span }: { span: Span }) {
  const t0 = new Date(span.start_time).getTime();
  return (
    <section className="rounded border border-line bg-panel-2">
      <div className="flex gap-2 border-b border-line/50 px-2.5 py-1.5 text-[11.5px]">
        <span className="w-16 font-mono text-faint">+0ms</span>
        <span className="text-muted">span started</span>
      </div>
      {span.events.map((e) => (
        <div key={e.id} className="border-b border-line/50 px-2.5 py-1.5 text-[11.5px]">
          <div className="flex gap-2">
            <span className="w-16 font-mono text-faint">+{Math.round(new Date(e.timestamp).getTime() - t0)}ms</span>
            <span className={e.name === "exception" ? "text-err" : "text-fg"}>{e.name}</span>
          </div>
          {e.attributes && (
            <div className="mt-1 pl-[72px]">
              <JsonView value={e.attributes} collapseDepth={2} />
            </div>
          )}
        </div>
      ))}
      <div className="flex gap-2 px-2.5 py-1.5 text-[11.5px]">
        <span className="w-16 font-mono text-faint">
          {span.end_time ? `+${Math.round(new Date(span.end_time).getTime() - t0)}ms` : "…"}
        </span>
        <span className="text-muted">{span.end_time ? `span ended (${span.status})` : "still running"}</span>
      </div>
    </section>
  );
}

function ErrorsTab({ span, issues, onSelect }: { span: Span; issues: DiagnosticIssue[]; onSelect: (id: string) => void }) {
  const origin = span.error?.attributes?.origin_span_id as string | undefined;
  if (!span.error && issues.length === 0) {
    return <div className="p-2 text-[12px] text-muted">No errors or diagnostic issues recorded for this operation.</div>;
  }
  return (
    <>
      {span.error && (
        <section className="rounded border border-err/40 bg-err/5 p-2.5">
          <div className="font-mono text-[12px] font-semibold text-err">{span.error.type ?? "Error"}</div>
          <div className="mt-1 whitespace-pre-wrap text-[12.5px]">{span.error.message}</div>
          {origin && origin !== span.id && (
            <button onClick={() => onSelect(origin)} className="mt-2 text-[11.5px] text-accent hover:underline">
              Exception propagated from a nested span — go to origin →
            </button>
          )}
        </section>
      )}
      {span.error?.stacktrace && <ValueBlock title="Stack trace" value={span.error.stacktrace} asText />}
      {issues.map((issue) => (
        <IssueCard key={issue.id} issue={issue} />
      ))}
    </>
  );
}

function CompareTab({
  span,
  prev,
  parent,
  spans,
  onSelect,
}: {
  span: Span;
  prev: Span | null;
  parent: Span | null;
  spans: Span[];
  onSelect: (id: string) => void;
}) {
  const consumers = useMemo(() => consumersOf(spans, span), [spans, span]);
  const sources = useMemo(
    () => spans.filter((s) => s.id !== span.id && consumersOf([span], s).some((c) => c.id === span.id)),
    [spans, span],
  );
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5 text-[12px]">
        <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">Data flow (from recorded values)</div>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-faint">input contains output of</span>
          {sources.length ? sources.map((s) => <SpanLink key={s.id} span={s} onSelect={onSelect} />) : <span className="text-faint">—</span>}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-faint">output reused by</span>
          {consumers.length ? consumers.map((s) => <SpanLink key={s.id} span={s} onSelect={onSelect} />) : <span className="text-faint">—</span>}
        </div>
      </section>
      {prev ? (
        <div className="grid grid-cols-2 gap-2">
          <div className="min-w-0 space-y-1">
            <div className="text-[11px] text-muted">
              last completed before this step: <SpanLink span={prev} onSelect={onSelect} />
            </div>
            <ValueBlock title="Previous output" value={prev.output} asText />
          </div>
          <div className="min-w-0 space-y-1">
            <div className="text-[11px] text-muted">current: {span.name}</div>
            <ValueBlock title="Current input" value={span.input} asText />
          </div>
        </div>
      ) : (
        <div className="text-[12px] text-muted">No operation had completed before this one started.</div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <ValueBlock title="Current input" value={span.input} asText defaultOpen={false} />
        <ValueBlock title="Current output" value={span.output} asText defaultOpen={false} />
      </div>
      {parent && <ValueBlock title={`Parent input (${parent.name})`} value={parent.input} asText defaultOpen={false} />}
    </>
  );
}

function StateTab({
  span,
  spans,
  index,
  trace,
  onSelect,
}: {
  span: Span;
  spans: Span[];
  index: number;
  trace: TraceDetail;
  onSelect: (id: string) => void;
}) {
  const at = new Date(span.start_time).getTime();
  const before = spans.slice(0, Math.max(0, index));
  const completed = before.filter((s) => s.end_time && new Date(s.end_time).getTime() <= at);
  const active = before.filter((s) => !s.end_time || new Date(s.end_time).getTime() > at);
  const failed = completed.filter((s) => s.status === "error");
  const snapshot = [...completed]
    .reverse()
    .find((s) => s.metadata?.kind === "langgraph_node" || s.metadata?.kind === "chain");
  return (
    <>
      <section className="rounded border border-line bg-panel-2 p-2.5 text-[12px]">
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Workflow state when this step started (recorded, not re-executed)
        </div>
        <KV
          rows={[
            ["step", `${index + 1} of ${spans.length}`],
            ["completed before", `${completed.length} operation(s)`],
            ["failed so far", failed.length ? <span className="text-err">{failed.length}</span> : "0"],
            ["enclosing / running", active.length ? `${active.length} span(s)` : "none"],
          ]}
        />
        {active.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1">
            {active.map((s) => (
              <SpanLink key={s.id} span={s} onSelect={onSelect} />
            ))}
          </div>
        )}
      </section>
      {snapshot ? (
        <ValueBlock title={`Latest state snapshot — output of '${snapshot.name}'`} value={snapshot.output} defaultOpen />
      ) : (
        <ValueBlock title="Trace input (initial state)" value={trace.input} asText />
      )}
      <section className="rounded border border-line bg-panel-2">
        <header className="border-b border-line/60 px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Completed operations
        </header>
        {completed.length === 0 && <div className="p-2.5 text-[12px] text-faint">None — this is where execution begins.</div>}
        {completed.map((s) => (
          <div key={s.id} className="flex items-center gap-2 border-b border-line/40 px-2.5 py-1 text-[11.5px] last:border-0">
            <SpanLink span={s} onSelect={onSelect} />
            <span className={`ml-auto font-mono text-[10.5px] ${s.status === "error" ? "text-err" : "text-faint"}`}>
              {s.status} · {formatDuration(s.duration_ms)}
            </span>
          </div>
        ))}
      </section>
      <div className="text-[10.5px] text-faint">trace {shortId(trace.id)} · state is reconstructed from stored spans only</div>
    </>
  );
}
