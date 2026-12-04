import { statusMeta, typeMeta } from "@/lib/spanMeta";

export function StatusDot({ status, className = "" }: { status: string; className?: string }) {
  const meta = statusMeta(status);
  return (
    <span
      className={`inline-block h-2 w-2 shrink-0 rounded-full ${status === "running" ? "running-pulse" : ""} ${className}`}
      style={{ background: meta.color }}
      title={meta.label}
    />
  );
}

export function StatusBadge({ status }: { status: string }) {
  const meta = statusMeta(status);
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-[11px] font-medium"
      style={{ color: meta.color, background: `${meta.color}1a` }}
    >
      <StatusDot status={status} />
      {meta.label}
    </span>
  );
}

export function TypeBadge({ type, compact = false }: { type: string; compact?: boolean }) {
  const meta = typeMeta(type);
  return (
    <span
      className="inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wide"
      style={{ color: meta.color, background: `${meta.color}1f` }}
      title={meta.label}
    >
      {compact ? meta.short : meta.label}
    </span>
  );
}

export function ModeBadge({ mode }: { mode: string | null | undefined }) {
  if (!mode) return null;
  const isMock = mode === "mock";
  return (
    <span
      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${
        isMock ? "border-warn/40 text-warn" : "border-accent/40 text-accent"
      }`}
      title={isMock ? "Deterministic mock model — no real LLM was called" : `Executed against a ${mode} model`}
    >
      {isMock ? "mock" : mode}
    </span>
  );
}
