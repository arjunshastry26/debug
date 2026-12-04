import { useApplications } from "@/hooks/queries";
import { SPAN_TYPE_META, SPAN_TYPES } from "@/lib/spanMeta";
import type { TraceFilters } from "@/types/api";

const select =
  "h-7 rounded border border-line bg-panel-2 px-2 text-[12px] text-fg outline-none focus:border-accent";

export function TraceFilterBar({
  filters,
  onChange,
}: {
  filters: TraceFilters;
  onChange: (next: TraceFilters) => void;
}) {
  const apps = useApplications();
  const set = (patch: Partial<TraceFilters>) => onChange({ ...filters, ...patch, offset: 0 });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        value={filters.q ?? ""}
        onChange={(e) => set({ q: e.target.value || undefined })}
        placeholder="Search name, trace id, application…"
        className="h-7 w-72 rounded border border-line bg-panel-2 px-2 text-[12px] outline-none placeholder:text-faint focus:border-accent"
      />
      <select className={select} value={filters.status ?? ""} onChange={(e) => set({ status: e.target.value || undefined })}>
        <option value="">Any status</option>
        <option value="success">success</option>
        <option value="error">error</option>
        <option value="running">running</option>
        <option value="interrupted">interrupted</option>
      </select>
      <select
        className={select}
        value={filters.application ?? ""}
        onChange={(e) => set({ application: e.target.value || undefined })}
      >
        <option value="">All applications</option>
        {apps.data?.map((a) => (
          <option key={a.id} value={a.name}>
            {a.name} ({a.trace_count})
          </option>
        ))}
      </select>
      <select
        className={select}
        value={filters.span_type ?? ""}
        onChange={(e) => set({ span_type: e.target.value || undefined })}
      >
        <option value="">Contains any span type</option>
        {SPAN_TYPES.map((t) => (
          <option key={t} value={t}>
            contains {SPAN_TYPE_META[t].label.toLowerCase()}
          </option>
        ))}
      </select>
      <select
        className={select}
        value={filters.execution_mode ?? ""}
        onChange={(e) => set({ execution_mode: e.target.value || undefined })}
      >
        <option value="">Mock + real</option>
        <option value="mock">Mock model only</option>
        <option value="openai">OpenAI only</option>
        <option value="groq">Groq only</option>
        <option value="local">Local model only</option>
      </select>
      <label className="flex items-center gap-1.5 text-[12px] text-muted">
        <input
          type="checkbox"
          checked={filters.has_errors === true}
          onChange={(e) => set({ has_errors: e.target.checked ? true : undefined })}
          className="accent-[#f87171]"
        />
        with failed spans
      </label>
    </div>
  );
}
