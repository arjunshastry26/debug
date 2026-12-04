import { Link } from "react-router-dom";
import type { RagRetrievalView } from "@/types/api";
import { StatusDot } from "@/components/Badges";
import { ValueBlock } from "@/components/JsonView";

const STAGE_LABELS: Record<string, string> = {
  user_query: "User query",
  query_embedding: "Query embedding",
  vector_retrieval: "Vector retrieval",
  retrieved_chunks: "Retrieved chunks",
  context_construction: "Context construction",
  llm_invocation: "LLM invocation",
  generated_response: "Generated response",
};

function ScoreBar({ score, threshold }: { score: number | null; threshold: number }) {
  if (score === null) return <span className="font-mono text-[11px] text-faint">n/a</span>;
  const pct = Math.max(0, Math.min(1, score)) * 100;
  const low = score < threshold;
  return (
    <div className="flex items-center gap-2">
      <div className="relative h-1.5 w-24 rounded bg-raised">
        <div className="absolute inset-y-0 left-0 rounded" style={{ width: `${pct}%`, background: low ? "#fbbf24" : "#34d399" }} />
        <div className="absolute -top-0.5 h-2.5 w-px bg-fg/50" style={{ left: `${threshold * 100}%` }} title={`threshold ${threshold}`} />
      </div>
      <span className={`font-mono text-[11px] ${low ? "text-warn" : "text-fg"}`}>{score.toFixed(3)}</span>
    </div>
  );
}

export function RagRetrievalCard({ view, traceId }: { view: RagRetrievalView; traceId: string }) {
  const threshold = view.score_threshold ?? 0.5;
  const used = view.documents.filter((d) => d.in_context).length;
  return (
    <article className="rounded-md border border-line bg-panel">
      <header className="flex items-center gap-2 border-b border-line px-3 py-2">
        <StatusDot status={view.status} />
        <span className="text-[13px] font-semibold">{view.span_name}</span>
        <span className="text-[11.5px] text-muted">
          {view.documents.length} retrieved · {used} passed to model
          {view.top_k ? ` · top_k=${view.top_k}` : ""}
          {view.embedding_model ? ` · ${view.embedding_model}` : ""}
        </span>
        <Link to={`/trace/${traceId}?span=${view.span_id}`} className="ml-auto text-[11.5px] text-accent hover:underline">
          Open in debugger →
        </Link>
      </header>

      {/* pipeline */}
      <div className="flex flex-wrap items-stretch gap-1 border-b border-line px-3 py-3">
        {view.stages.map((stage, i) => {
          const missing = !stage.span_id;
          const body = (
            <div
              className={`h-full w-[148px] rounded border px-2 py-1.5 ${
                missing
                  ? "border-dashed border-line text-faint"
                  : stage.status === "error"
                    ? "border-err/60 bg-err/5"
                    : "border-line-strong bg-panel-2 hover:border-accent"
              }`}
            >
              <div className="flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted">
                {stage.status && <StatusDot status={stage.status} />}
                {STAGE_LABELS[stage.stage] ?? stage.stage}
              </div>
              <div className="mt-0.5 line-clamp-2 text-[11.5px] text-fg/90" title={stage.summary ?? ""}>
                {missing ? "not recorded" : stage.summary ?? stage.span_name}
              </div>
            </div>
          );
          return (
            <div key={stage.stage} className="flex items-center gap-1">
              {stage.span_id ? <Link to={`/trace/${traceId}?span=${stage.span_id}`}>{body}</Link> : body}
              {i < view.stages.length - 1 && <span className="text-faint">→</span>}
            </div>
          );
        })}
      </div>

      {view.warnings.length > 0 && (
        <div className="space-y-1 border-b border-line bg-warn/5 px-3 py-2">
          {view.warnings.map((w) => (
            <div key={w} className="text-[12px] text-warn">
              ⚠ {w}
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 border-b border-line px-3 py-2.5 text-[12px]">
        <div>
          <div className="mb-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted">Original user query</div>
          <div className="whitespace-pre-wrap">{view.user_query ?? <span className="text-faint">not recorded</span>}</div>
        </div>
        <div>
          <div className="mb-0.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted">Query used for vector search</div>
          <div className="whitespace-pre-wrap font-mono text-[12px]">
            {view.search_query ?? <span className="text-faint">not recorded</span>}
          </div>
        </div>
      </div>

      <table className="w-full text-left text-[12px]">
        <thead className="text-[10.5px] uppercase tracking-wider text-muted">
          <tr className="border-b border-line">
            <th className="w-12 px-3 py-1.5 font-medium">Rank</th>
            <th className="w-40 px-2 py-1.5 font-medium">Document</th>
            <th className="w-44 px-2 py-1.5 font-medium">Similarity</th>
            <th className="w-32 px-2 py-1.5 font-medium">Passed to LLM</th>
            <th className="px-2 py-1.5 font-medium">Chunk</th>
          </tr>
        </thead>
        <tbody>
          {view.documents.length === 0 && (
            <tr>
              <td colSpan={5} className="px-3 py-3 text-warn">
                No documents retrieved.
              </td>
            </tr>
          )}
          {view.documents.map((d) => (
            <tr
              key={d.id}
              className={`border-b border-line/50 align-top ${d.empty ? "bg-err/5" : d.low_score ? "bg-warn/5" : ""} ${
                d.in_context === false ? "opacity-70" : ""
              }`}
            >
              <td className="px-3 py-2 font-mono text-faint">#{d.rank + 1}</td>
              <td className="px-2 py-2 font-mono text-[11.5px]">{d.document_id}</td>
              <td className="px-2 py-2">
                <ScoreBar score={d.score} threshold={threshold} />
                {d.low_score && <div className="mt-0.5 text-[10.5px] text-warn">below {threshold}</div>}
              </td>
              <td className="px-2 py-2 text-[11.5px]">
                {d.in_context === true && <span className="text-ok">✓ yes</span>}
                {d.in_context === false && <span className="text-warn">✗ no</span>}
                {d.in_context === null && <span className="text-faint">unknown</span>}
                <div className="text-[10px] text-faint">{d.in_context_source}</div>
              </td>
              <td className="px-2 py-2">
                {d.empty ? (
                  <span className="text-err">empty content</span>
                ) : (
                  <div className="line-clamp-4 whitespace-pre-wrap text-fg/90" title={d.content ?? ""}>
                    {d.content}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="grid grid-cols-2 gap-2 p-3">
        <ValueBlock title="Context passed to the LLM" value={view.llm_context} asText emptyText={view.llm_span_id ? "empty" : "no LLM call recorded"} tone={view.llm_span_id && !view.llm_context ? "warn" : undefined} />
        <ValueBlock title="Generated response" value={view.generated_response} asText />
      </div>
    </article>
  );
}
