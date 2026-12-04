import { useNavigate, useSearchParams } from "react-router-dom";
import { useTraceList } from "@/hooks/queries";
import { TraceFilterBar } from "@/features/traces/TraceFilterBar";
import { ModeBadge, StatusBadge } from "@/components/Badges";
import { Empty, ErrorState, Loading } from "@/components/States";
import { formatDuration, formatTime, relativeTime } from "@/lib/format";
import type { TraceFilters } from "@/types/api";

const PAGE_SIZE = 50;

function readFilters(params: URLSearchParams): TraceFilters {
  return {
    q: params.get("q") ?? undefined,
    status: params.get("status") ?? undefined,
    application: params.get("application") ?? undefined,
    span_type: params.get("span_type") ?? undefined,
    execution_mode: params.get("execution_mode") ?? undefined,
    has_errors: params.get("has_errors") === "true" ? true : undefined,
    offset: Number(params.get("offset") ?? 0),
    limit: PAGE_SIZE,
  };
}

export function TraceExplorerPage() {
  const [params, setParams] = useSearchParams();
  const filters = readFilters(params);
  const navigate = useNavigate();
  const list = useTraceList(filters);

  const update = (next: TraceFilters) => {
    const out = new URLSearchParams();
    for (const [key, value] of Object.entries(next)) {
      if (key === "limit" || value === undefined || value === "" || (key === "offset" && !value)) continue;
      out.set(key, String(value));
    }
    setParams(out, { replace: true });
  };

  const total = list.data?.total ?? 0;
  const offset = filters.offset ?? 0;

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-line bg-panel px-4 py-3">
        <div className="mb-2.5 flex items-baseline gap-3">
          <h1 className="text-[15px] font-semibold">Trace Explorer</h1>
          <span className="text-[12px] text-muted">
            {list.data ? `${total} trace${total === 1 ? "" : "s"}` : ""}
          </span>
          {list.isFetching && <span className="text-[11px] text-faint">refreshing…</span>}
        </div>
        <TraceFilterBar filters={filters} onChange={update} />
      </header>

      <div className="min-h-0 flex-1 overflow-auto">
        {list.isLoading && <Loading />}
        {list.error && <ErrorState error={list.error} />}
        {list.data && list.data.items.length === 0 && (
          <Empty title="No traces match">
            Instrument an application with the <code className="font-mono">tracelens</code> SDK or run the demo agent:
            <pre className="mt-2 rounded bg-panel-2 p-2 text-left font-mono text-[11px] text-fg">
              python demo/agent.py --scenario all
            </pre>
          </Empty>
        )}
        {list.data && list.data.items.length > 0 && (
          <table className="w-full border-collapse text-left text-[12px]">
            <thead className="sticky top-0 z-10 bg-panel text-[11px] uppercase tracking-wider text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-2 py-2 font-medium">Name</th>
                <th className="px-2 py-2 font-medium">Trace ID</th>
                <th className="px-2 py-2 font-medium">Application</th>
                <th className="px-2 py-2 font-medium">Started</th>
                <th className="px-2 py-2 text-right font-medium">Duration</th>
                <th className="px-2 py-2 text-right font-medium">Spans</th>
                <th className="px-4 py-2 text-right font-medium">Failed spans</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((t) => (
                <tr
                  key={t.id}
                  onClick={() => navigate(`/trace/${t.id}`)}
                  className="cursor-pointer border-b border-line/50 hover:bg-panel-2"
                >
                  <td className="px-4 py-2">
                    <StatusBadge status={t.status} />
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{t.name}</span>
                      <ModeBadge mode={t.execution_mode} />
                      {t.tags?.map((tag) => (
                        <span key={tag} className="rounded bg-raised px-1 text-[10px] text-muted">
                          {tag}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-2 py-2 font-mono text-[11px] text-muted" title={t.id}>
                    {t.id.slice(0, 13)}…
                  </td>
                  <td className="px-2 py-2 text-muted">{t.application}</td>
                  <td className="px-2 py-2 text-muted" title={formatTime(t.start_time)}>
                    {relativeTime(t.start_time)}
                  </td>
                  <td className="px-2 py-2 text-right font-mono">{formatDuration(t.duration_ms)}</td>
                  <td className="px-2 py-2 text-right font-mono">{t.span_count}</td>
                  <td className={`px-4 py-2 text-right font-mono ${t.error_count ? "text-err" : "text-faint"}`}>
                    {t.error_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {total > PAGE_SIZE && (
        <footer className="flex items-center justify-end gap-2 border-t border-line bg-panel px-4 py-2 text-[12px]">
          <span className="text-muted">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <button
            disabled={offset === 0}
            onClick={() => update({ ...filters, offset: Math.max(0, offset - PAGE_SIZE) })}
            className="rounded border border-line px-2 py-0.5 disabled:opacity-40"
          >
            Previous
          </button>
          <button
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => update({ ...filters, offset: offset + PAGE_SIZE })}
            className="rounded border border-line px-2 py-0.5 disabled:opacity-40"
          >
            Next
          </button>
        </footer>
      )}
    </div>
  );
}
