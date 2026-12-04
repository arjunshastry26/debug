import { Link } from "react-router-dom";
import { useState } from "react";
import { useTraceList } from "@/hooks/queries";
import { formatDuration, relativeTime } from "@/lib/format";
import { StatusDot } from "@/components/Badges";

/** Compact trace navigation list used in the debugger sidebar. */
export function TraceList({ activeId, linkPrefix = "/trace" }: { activeId?: string; linkPrefix?: string }) {
  const [q, setQ] = useState("");
  const list = useTraceList({ q: q || undefined, limit: 100 });
  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-line p-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Filter traces…"
          className="h-7 w-full rounded border border-line bg-panel-2 px-2 text-[12px] outline-none placeholder:text-faint focus:border-accent"
        />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {list.data?.items.map((t) => (
          <Link
            key={t.id}
            to={`${linkPrefix}/${t.id}`}
            className={`block border-b border-line/50 px-3 py-2 ${
              t.id === activeId ? "bg-raised" : "hover:bg-panel-2"
            }`}
          >
            <div className="flex items-center gap-2">
              <StatusDot status={t.status} />
              <span className="truncate text-[12px] font-medium">{t.name}</span>
            </div>
            <div className="mt-0.5 flex gap-2 pl-4 font-mono text-[10.5px] text-faint">
              <span>{t.id.slice(0, 8)}</span>
              <span>{formatDuration(t.duration_ms)}</span>
              <span>{t.span_count} spans</span>
              {t.error_count > 0 && <span className="text-err">{t.error_count} err</span>}
              <span className="ml-auto">{relativeTime(t.start_time)}</span>
            </div>
          </Link>
        ))}
        {list.data && list.data.items.length === 0 && (
          <div className="p-4 text-center text-[12px] text-muted">No traces</div>
        )}
      </div>
    </div>
  );
}
