import type { ReactNode } from "react";

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="flex h-full items-center justify-center p-6 text-[12px] text-muted">{label}</div>;
}

export function ErrorState({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div className="m-4 rounded border border-err/40 bg-err/10 p-3 text-[12px] text-err">
      <div className="font-semibold">Request failed</div>
      <div className="mt-1 font-mono">{message}</div>
      <div className="mt-2 text-muted">Is the TraceLens API running and reachable at /api/v1?</div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
      <div className="text-[13px] font-medium text-fg">{title}</div>
      {children && <div className="max-w-md text-[12px] text-muted">{children}</div>}
    </div>
  );
}
