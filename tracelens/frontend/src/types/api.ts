// Types mirroring the TraceLens backend API (backend/app/schemas/read.py).

export type SpanStatus = "running" | "success" | "error" | "interrupted";
export type SpanType =
  | "user_input"
  | "prompt_construction"
  | "llm_invocation"
  | "agent_decision"
  | "tool_selection"
  | "tool_execution"
  | "retrieval"
  | "embedding"
  | "custom"
  | "final_generation";

export type Json = unknown;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface TraceSummary {
  id: string;
  name: string;
  application: string;
  status: SpanStatus;
  start_time: string;
  end_time: string | null;
  duration_ms: number | null;
  span_count: number;
  error_count: number;
  tags: string[] | null;
  execution_mode: string | null;
}

export interface TraceDetail extends TraceSummary {
  input: Json;
  output: Json;
  metadata: Record<string, Json> | null;
}

export interface SpanEvent {
  id: string;
  span_id: string;
  trace_id: string;
  name: string;
  timestamp: string;
  attributes: Record<string, Json> | null;
}

export interface RetrievalDocument {
  id: string;
  document_id: string;
  rank: number;
  score: number | null;
  content: string | null;
  metadata: Record<string, Json> | null;
  used_in_context: boolean | null;
}

export interface ToolCall {
  id?: string | null;
  name: string;
  arguments?: Json;
  raw_arguments?: string | null;
}

export interface LLMDetails {
  model?: string;
  provider?: string;
  system_prompt?: string;
  user_prompt?: string;
  context?: Json;
  messages?: Json[];
  parameters?: Record<string, Json>;
  available_tools?: Json[];
  tool_calls?: ToolCall[];
  response_text?: string;
  structured_output?: Json;
  raw_response?: Json;
  token_usage?: Record<string, Json>;
  response_metadata?: Record<string, Json>;
  output_schema?: Record<string, Json>;
  is_mock?: boolean;
}

export interface ToolDetails {
  name: string;
  arguments?: Json;
  result?: Json;
  status?: string;
  args_schema?: Record<string, Json>;
  tool_call_id?: string;
}

export interface RetrievalDetails {
  query?: string;
  search_query?: string;
  top_k?: number;
  score_threshold?: number;
  embedding_model?: string;
  vector_store?: string;
}

export interface ErrorInfo {
  type?: string;
  message?: string;
  stacktrace?: string;
  attributes?: Record<string, Json>;
}

export interface Span {
  id: string;
  trace_id: string;
  parent_span_id: string | null;
  sequence: number;
  name: string;
  span_type: SpanType;
  status: SpanStatus;
  start_time: string;
  end_time: string | null;
  duration_ms: number | null;
  input: Json;
  output: Json;
  metadata: Record<string, Json> | null;
  error: ErrorInfo | null;
  llm: LLMDetails | null;
  tool: ToolDetails | null;
  retrieval: RetrievalDetails | null;
  events: SpanEvent[];
  documents: RetrievalDocument[];
}

export interface GraphNode {
  id: string;
  parent_id: string | null;
  name: string;
  span_type: SpanType;
  status: SpanStatus;
  duration_ms: number | null;
  start_offset_ms: number;
  depth: number;
  order: number;
  child_count: number;
  descendant_count: number;
  has_error_descendant: boolean;
  orphan: boolean;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "child" | "sequence";
}

export interface ExecutionGraph {
  trace_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  root_ids: string[];
  execution_order: string[];
  max_depth: number;
}

export interface DiagnosticIssue {
  id: string;
  issue_type: string;
  severity: "error" | "warning";
  span_id: string | null;
  span_name: string | null;
  title: string;
  description: string;
  evidence: Record<string, Json>;
  suggestion: string;
}

export interface TraceDiagnostics {
  trace_id: string;
  issues: DiagnosticIssue[];
  error_count: number;
  warning_count: number;
}

export interface TraceEvent {
  timestamp: string;
  kind: "span_start" | "span_end" | "event";
  name: string;
  span_id: string;
  span_name: string;
  span_type: SpanType;
  status: SpanStatus | null;
  attributes: Record<string, Json> | null;
}

export interface RagDocumentView {
  id: string;
  document_id: string;
  rank: number;
  score: number | null;
  content: string | null;
  metadata: Record<string, Json> | null;
  in_context: boolean | null;
  in_context_source: "recorded" | "inferred" | "unknown";
  low_score: boolean;
  empty: boolean;
}

export interface RagStage {
  stage: string;
  span_id: string | null;
  span_name: string | null;
  status: SpanStatus | null;
  summary: string | null;
}

export interface RagRetrievalView {
  span_id: string;
  span_name: string;
  status: SpanStatus;
  user_query: string | null;
  search_query: string | null;
  top_k: number | null;
  score_threshold: number | null;
  embedding_model: string | null;
  documents: RagDocumentView[];
  stages: RagStage[];
  llm_span_id: string | null;
  llm_context: Json;
  generated_response: Json;
  warnings: string[];
}

export interface TraceRagView {
  trace_id: string;
  low_score_threshold: number;
  retrievals: RagRetrievalView[];
}

export interface Application {
  id: string;
  name: string;
  description: string | null;
  trace_count: number;
}

export interface TraceFilters {
  q?: string;
  status?: string;
  application?: string;
  span_type?: string;
  has_errors?: boolean;
  execution_mode?: string;
  limit?: number;
  offset?: number;
}
