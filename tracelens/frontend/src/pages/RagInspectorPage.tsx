import { useParams } from "react-router-dom";
import { useRag, useTrace } from "@/hooks/queries";
import { TraceList } from "@/features/traces/TraceList";
import { RagRetrievalCard } from "@/features/rag/RagRetrievalCard";
import { Empty, ErrorState, Loading } from "@/components/States";
import { ModeBadge, StatusBadge } from "@/components/Badges";
import { useTraceList } from "@/hooks/queries";
import { Link } from "react-router-dom";
import { StatusDot } from "@/components/Badges";
import { relativeTime } from "@/lib/format";

function RetrievalTraceList({ activeId }: { activeId?: string }) {
  const list = useTraceList({ span_type: "retrieval", limit: 100 });
  return (
    <div>
      {list.data?.items.map((t) => (
        <Link
          key={t.id}
          to={`/rag/${t.id}`}
          className={`block border-b border-line/50 px-3 py-2 ${t.id === activeId ? "bg-raised" : "hover:bg-panel-2"}`}
        >
          <div className="flex items-center gap-2">
            <StatusDot status={t.status} />
            <span className="truncate text-[12px] font-medium">{t.name}</span>
          </div>
          <div className="mt-0.5 pl-4 font-mono text-[10.5px] text-faint">
            {t.id.slice(0, 8)} · {relativeTime(t.start_time)}
          </div>
        </Link>
      ))}
      {list.data?.items.length === 0 && <div className="p-4 text-[12px] text-muted">No traces with retrieval spans.</div>}
    </div>
  );
}

export function RagInspectorPage() {
  const { traceId } = useParams();
  const trace = useTrace(traceId);
  const rag = useRag(traceId);
  return (
    <div className="flex h-full">
      <aside className="flex w-[270px] shrink-0 flex-col border-r border-line bg-panel">
        <div className="border-b border-line px-3 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Traces with retrieval
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <RetrievalTraceList activeId={traceId} />
        </div>
        <details className="border-t border-line">
          <summary className="cursor-pointer px-3 py-2 text-[11px] text-muted">All traces</summary>
          <div className="h-64">
            <TraceList activeId={traceId} linkPrefix="/rag" />
          </div>
        </details>
      </aside>
      <section className="min-w-0 flex-1 overflow-y-auto">
        <header className="border-b border-line bg-panel px-4 py-3">
          <h1 className="text-[15px] font-semibold">RAG Inspector</h1>
          <p className="mt-0.5 text-[12px] text-muted">
            Query → embedding → retrieval → chunks → context → LLM → response, reconstructed from recorded spans. Shows
            which retrieved chunks actually reached the model and flags empty, missing and low-scoring results.
          </p>
          {trace.data && (
            <div className="mt-2 flex items-center gap-2 text-[12px]">
              <span className="font-medium">{trace.data.name}</span>
              <StatusBadge status={trace.data.status} />
              <ModeBadge mode={trace.data.execution_mode} />
              <Link to={`/trace/${trace.data.id}`} className="text-accent hover:underline">
                open trace debugger →
              </Link>
            </div>
          )}
        </header>
        <div className="space-y-4 p-4">
          {!traceId && <Empty title="Select a trace">Pick a trace with retrieval operations from the list.</Empty>}
          {traceId && rag.isLoading && <Loading />}
          {rag.error && <ErrorState error={rag.error} />}
          {rag.data && rag.data.retrievals.length === 0 && (
            <Empty title="No retrieval operations in this trace">
              Record retrievals with <code className="font-mono">span.record_retrieval(query, documents)</code> or the
              LangChain retriever callbacks.
            </Empty>
          )}
          {rag.data?.retrievals.map((view) => (
            <RagRetrievalCard key={view.span_id} view={view} traceId={rag.data.trace_id} />
          ))}
        </div>
      </section>
    </div>
  );
}
