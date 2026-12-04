import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/services/api";
import type { TraceFilters } from "@/types/api";

export const traceKeys = {
  all: ["trace"] as const,
  list: (filters: TraceFilters) => ["traces", filters] as const,
  detail: (id: string) => ["trace", id, "detail"] as const,
  spans: (id: string) => ["trace", id, "spans"] as const,
  graph: (id: string) => ["trace", id, "graph"] as const,
  diagnostics: (id: string) => ["trace", id, "diagnostics"] as const,
  events: (id: string) => ["trace", id, "events"] as const,
  rag: (id: string) => ["trace", id, "rag"] as const,
};

export function useTraceList(filters: TraceFilters, refetchInterval: number | false = 5000) {
  return useQuery({
    queryKey: traceKeys.list(filters),
    queryFn: () => api.traces(filters),
    placeholderData: keepPreviousData,
    refetchInterval,
  });
}

export function useTrace(id: string | undefined) {
  return useQuery({ queryKey: traceKeys.detail(id ?? ""), queryFn: () => api.trace(id!), enabled: !!id });
}

export function useSpans(id: string | undefined) {
  return useQuery({
    queryKey: traceKeys.spans(id ?? ""),
    queryFn: async () => (await api.spans(id!)).items,
    enabled: !!id,
  });
}

export function useGraph(id: string | undefined) {
  return useQuery({ queryKey: traceKeys.graph(id ?? ""), queryFn: () => api.graph(id!), enabled: !!id });
}

export function useDiagnostics(id: string | undefined) {
  return useQuery({
    queryKey: traceKeys.diagnostics(id ?? ""),
    queryFn: () => api.diagnostics(id!),
    enabled: !!id,
  });
}

export function useTraceEvents(id: string | undefined) {
  return useQuery({ queryKey: traceKeys.events(id ?? ""), queryFn: () => api.events(id!), enabled: !!id });
}

export function useRag(id: string | undefined) {
  return useQuery({ queryKey: traceKeys.rag(id ?? ""), queryFn: () => api.rag(id!), enabled: !!id });
}

export function useApplications() {
  return useQuery({ queryKey: ["applications"], queryFn: api.applications, staleTime: 30_000 });
}
