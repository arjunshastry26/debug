import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/services/api";
import { traceKeys } from "./queries";

export type StreamState = "idle" | "connecting" | "live" | "unavailable";

/**
 * Subscribe to a trace's Server-Sent Events stream. Every update invalidates the
 * cached trace queries so the graph, tree and timeline re-render with new spans.
 * Historical inspection keeps working when streaming is unavailable.
 */
export function useTraceStream(traceId: string | undefined, enabled: boolean) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<StreamState>("idle");
  const [updates, setUpdates] = useState(0);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    if (!traceId || !enabled || typeof EventSource === "undefined") {
      setState("idle");
      return;
    }
    setState("connecting");
    const source = new EventSource(api.streamUrl(traceId));
    const refresh = () => {
      if (timer.current !== null) return;
      timer.current = window.setTimeout(() => {
        timer.current = null;
        queryClient.invalidateQueries({ queryKey: ["trace", traceId] });
        queryClient.invalidateQueries({ queryKey: ["traces"] });
      }, 200);
    };
    source.addEventListener("snapshot", () => setState("live"));
    source.addEventListener("update", () => {
      setUpdates((n) => n + 1);
      refresh();
    });
    source.onerror = () => {
      setState(source.readyState === EventSource.CLOSED ? "unavailable" : "connecting");
    };
    return () => {
      source.close();
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null;
    };
  }, [traceId, enabled, queryClient]);

  return { state, updates };
}

export { traceKeys };
