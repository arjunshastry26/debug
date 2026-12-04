import type {
  Application,
  ExecutionGraph,
  Page,
  Span,
  TraceDetail,
  TraceDiagnostics,
  TraceEvent,
  TraceFilters,
  TraceRagView,
  TraceSummary,
} from "@/types/api";

export const API_BASE: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function get<T>(path: string, params?: Record<string, unknown>): Promise<T> {
  const url = new URL(API_BASE + path, window.location.origin);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, String(value));
  }
  const response = await fetch(url.toString(), { headers: { Accept: "application/json" } });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export const api = {
  traces: (filters: TraceFilters) => get<Page<TraceSummary>>("/api/v1/traces", { ...filters }),
  trace: (id: string) => get<TraceDetail>(`/api/v1/traces/${id}`),
  spans: (id: string) => get<Page<Span>>(`/api/v1/traces/${id}/spans`, { limit: 10000 }),
  span: (id: string) => get<Span>(`/api/v1/spans/${id}`),
  graph: (id: string) => get<ExecutionGraph>(`/api/v1/traces/${id}/graph`),
  diagnostics: (id: string) => get<TraceDiagnostics>(`/api/v1/traces/${id}/diagnostics`),
  events: (id: string) => get<TraceEvent[]>(`/api/v1/traces/${id}/events`),
  rag: (id: string) => get<TraceRagView>(`/api/v1/traces/${id}/rag`),
  applications: () => get<Application[]>("/api/v1/applications"),
  streamUrl: (id: string) => new URL(`${API_BASE}/api/v1/traces/${id}/stream`, window.location.origin).toString(),
};
