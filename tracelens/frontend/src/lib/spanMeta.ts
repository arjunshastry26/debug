import type { SpanStatus, SpanType } from "@/types/api";

interface TypeMeta {
  label: string;
  short: string;
  color: string; // hex, used for stripes / icons
}

export const SPAN_TYPE_META: Record<SpanType, TypeMeta> = {
  user_input: { label: "User input", short: "IN", color: "#38bdf8" },
  prompt_construction: { label: "Prompt construction", short: "PR", color: "#a78bfa" },
  llm_invocation: { label: "LLM invocation", short: "LLM", color: "#818cf8" },
  agent_decision: { label: "Agent decision", short: "AD", color: "#f59e0b" },
  tool_selection: { label: "Tool selection", short: "TS", color: "#fb923c" },
  tool_execution: { label: "Tool execution", short: "TX", color: "#2dd4bf" },
  retrieval: { label: "Retrieval", short: "RET", color: "#e879f9" },
  embedding: { label: "Embedding", short: "EMB", color: "#c084fc" },
  custom: { label: "Custom", short: "OP", color: "#94a3b8" },
  final_generation: { label: "Final generation", short: "OUT", color: "#4ade80" },
};

export function typeMeta(type: string): TypeMeta {
  return SPAN_TYPE_META[type as SpanType] ?? SPAN_TYPE_META.custom;
}

export const STATUS_META: Record<SpanStatus, { label: string; color: string; text: string }> = {
  success: { label: "success", color: "#34d399", text: "text-ok" },
  error: { label: "error", color: "#f87171", text: "text-err" },
  running: { label: "running", color: "#60a5fa", text: "text-run" },
  interrupted: { label: "interrupted", color: "#fbbf24", text: "text-warn" },
};

export function statusMeta(status: string) {
  return STATUS_META[status as SpanStatus] ?? STATUS_META.running;
}

export const SPAN_TYPES = Object.keys(SPAN_TYPE_META) as SpanType[];
