import { useMemo, useState } from "react";
import type { Span } from "@/types/api";
import { typeMeta, statusMeta } from "@/lib/spanMeta";
import { formatDuration } from "@/lib/format";
import { findProducers } from "./graphModel";

/** Chronological execution timeline (Gantt) with step-by-step controls. */
export function Timeline({
  spans,
  depthOf,
  selectedId,
  onSelect,
  stepMode,
  onToggleStepMode,
}: {
  spans: Span[]; // execution order
  depthOf: Map<string, number>;
  selectedId: string | null;
  onSelect: (id: string) => void;
  stepMode: boolean;
  onToggleStepMode: () => void;
}) {
  const [query, setQuery] = useState("");
  const producers = useMemo(() => findProducers(spans, query), [spans, query]);
  const producerIds = new Set(producers.map((s) => s.id));

  const { t0, total } = useMemo(() => {
    if (spans.length === 0) return { t0: 0, total: 1 };
    const starts = spans.map((s) => new Date(s.start_time).getTime());
    const ends = spans.map((s) =>
      s.end_time ? new Date(s.end_time).getTime() : Math.max(Date.now(), new Date(s.start_time).getTime()),
    );
    const begin = Math.min(...starts);
    return { t0: begin, total: Math.max(1, Math.max(...ends) - begin) };
  }, [spans]);

  const index = spans.findIndex((s) => s.id === selectedId);
  const go = (i: number) => {
    if (spans.length === 0) return;
    onSelect(spans[Math.max(0, Math.min(spans.length - 1, i))].id);
  };
  const current = index >= 0 ? spans[index] : null;
  const cursor = current ? ((new Date(current.start_time).getTime() - t0) / total) * 100 : null;

  const btn = "h-6 rounded border border-line px-1.5 text-[11px] text-muted hover:border-line-strong hover:text-fg disabled:opacity-40";

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-1.5 border-b border-line px-3 py-1.5">
        <span className="mr-1 text-[11px] font-semibold uppercase tracking-wider text-muted">Timeline</span>
        <button className={btn} onClick={() => go(0)} disabled={index <= 0} title="First step">
          ⏮
        </button>
        <button className={btn} onClick={() => go(index - 1)} disabled={index <= 0} title="Previous operation (←, k)">
          ◀ Prev
        </button>
        <span className="min-w-[92px] text-center font-mono text-[11px] text-fg">
          {index >= 0 ? `step ${index + 1} / ${spans.length}` : `${spans.length} steps`}
        </span>
        <button
          className={btn}
          onClick={() => go(index + 1)}
          disabled={index >= spans.length - 1}
          title="Next operation (→, j)"
        >
          Next ▶
        </button>
        <button className={btn} onClick={() => go(spans.length - 1)} disabled={index >= spans.length - 1} title="Last step">
          ⏭
        </button>
        <label className="ml-2 flex items-center gap-1.5 text-[11px] text-muted" title="Dim operations that had not started yet at the selected step">
          <input type="checkbox" checked={stepMode} onChange={onToggleStepMode} className="accent-[#7c9cff]" />
          step mode
        </label>
        <div className="ml-auto flex items-center gap-2">
          {query.length >= 2 && (
            <span className="text-[11px] text-muted">
              {producers.length === 0 ? (
                "no span produced this"
              ) : (
                <>
                  first produced by{" "}
                  <button className="text-accent hover:underline" onClick={() => onSelect(producers[0].id)}>
                    {producers[0].name}
                  </button>
                  {producers.length > 1 && ` (+${producers.length - 1})`}
                </>
              )}
            </span>
          )}
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Which step produced… (paste output text)"
            className="h-6 w-64 rounded border border-line bg-panel-2 px-2 text-[11px] outline-none placeholder:text-faint focus:border-accent"
          />
        </div>
      </div>
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        {cursor !== null && (
          <div
            className="pointer-events-none absolute bottom-0 top-0 z-10 w-px bg-accent/50"
            style={{ left: `calc(260px + (100% - 276px) * ${cursor / 100})` }}
          />
        )}
        {spans.map((s, i) => {
          const start = ((new Date(s.start_time).getTime() - t0) / total) * 100;
          const end = s.end_time ? new Date(s.end_time).getTime() : Date.now();
          const width = Math.max(0.4, ((end - new Date(s.start_time).getTime()) / total) * 100);
          const type = typeMeta(s.span_type);
          const status = statusMeta(s.status);
          const future = stepMode && index >= 0 && i > index;
          const selected = s.id === selectedId;
          return (
            <div
              key={s.id}
              onClick={() => onSelect(s.id)}
              className={`flex h-[22px] cursor-pointer items-center text-[11.5px] ${
                selected ? "bg-accent/15" : "hover:bg-panel-2"
              } ${future ? "opacity-30" : ""}`}
            >
              <div
                className="flex w-[260px] shrink-0 items-center gap-1.5 truncate pr-2"
                style={{ paddingLeft: 10 + (depthOf.get(s.id) ?? 0) * 12 }}
              >
                <span className="w-6 shrink-0 text-right font-mono text-[9.5px] text-faint">{i + 1}</span>
                <span className="font-mono text-[9px] font-semibold" style={{ color: type.color }}>
                  {type.short}
                </span>
                <span className={`truncate ${producerIds.has(s.id) ? "text-warn" : ""}`}>{s.name}</span>
              </div>
              <div className="relative mr-4 h-full flex-1">
                <div
                  className={`absolute top-[5px] h-[12px] rounded-sm ${s.status === "running" ? "running-pulse" : ""}`}
                  style={{
                    left: `${start}%`,
                    width: `${width}%`,
                    background: s.status === "error" ? "#f87171" : type.color,
                    opacity: selected ? 1 : 0.75,
                    outline: s.status === "error" || s.status === "interrupted" ? `1px solid ${status.color}` : undefined,
                  }}
                  title={`${s.name} · ${formatDuration(s.duration_ms)} · ${s.status}`}
                />
                <span
                  className="absolute top-[3px] whitespace-nowrap pl-1 font-mono text-[10px] text-faint"
                  style={{ left: `${Math.min(start + width, 92)}%` }}
                >
                  {formatDuration(s.duration_ms)}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
