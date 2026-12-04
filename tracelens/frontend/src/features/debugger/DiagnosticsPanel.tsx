import type { DiagnosticIssue } from "@/types/api";
import { JsonView } from "@/components/JsonView";
import { useState } from "react";

const LABELS: Record<string, string> = {
  llm_invocation_failed: "LLM failure",
  tool_execution_exception: "Tool exception",
  missing_tool_arguments: "Missing tool args",
  unknown_tool_selected: "Unknown tool",
  invalid_structured_output: "Invalid structured output",
  empty_model_response: "Empty response",
  failed_retrieval: "Retrieval problem",
  low_score_retrieval: "Low retrieval scores",
  missing_context: "Missing context",
  interrupted_execution: "Interrupted",
  invalid_parent_child: "Invalid parent/child",
  operation_failed: "Operation failed",
};

export function issueLabel(type: string) {
  return LABELS[type] ?? type;
}

export function IssueCard({
  issue,
  onSelectSpan,
  selected,
}: {
  issue: DiagnosticIssue;
  onSelectSpan?: (id: string) => void;
  selected?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const color = issue.severity === "error" ? "#f87171" : "#fbbf24";
  return (
    <div
      className={`rounded border bg-panel-2 ${selected ? "border-accent/60" : "border-line"}`}
      style={{ borderLeft: `3px solid ${color}` }}
    >
      <div className="px-2.5 py-2">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[9.5px] font-semibold uppercase" style={{ color }}>
            {issueLabel(issue.issue_type)}
          </span>
          {issue.span_id && onSelectSpan && (
            <button
              className="ml-auto truncate text-[11px] text-accent hover:underline"
              onClick={() => onSelectSpan(issue.span_id!)}
              title="Go to affected span"
            >
              {issue.span_name} →
            </button>
          )}
        </div>
        <div className="mt-1 text-[12px] font-medium text-fg">{issue.title}</div>
        <div className="mt-0.5 text-[11.5px] text-muted">{issue.description}</div>
        <div className="mt-1.5 rounded bg-raised/60 px-2 py-1 text-[11.5px] text-fg/90">
          <span className="text-faint">Debugging direction: </span>
          {issue.suggestion}
        </div>
        <button className="mt-1.5 text-[11px] text-faint hover:text-fg" onClick={() => setOpen((o) => !o)}>
          {open ? "▾ hide evidence" : "▸ show recorded evidence"}
        </button>
        {open && (
          <div className="mt-1 max-h-72 overflow-auto rounded bg-bg/50 p-2">
            <JsonView value={issue.evidence} collapseDepth={2} />
          </div>
        )}
      </div>
    </div>
  );
}

export function DiagnosticsPanel({
  issues,
  onSelectSpan,
  selectedId,
}: {
  issues: DiagnosticIssue[];
  onSelectSpan: (id: string) => void;
  selectedId: string | null;
}) {
  if (issues.length === 0) {
    return (
      <div className="p-4 text-[12px] text-muted">
        No issues detected. Checks cover failed LLM calls, tool exceptions, missing or malformed tool arguments,
        empty responses, retrieval failures and low scores, missing context, interrupted spans and broken
        parent/child links.
      </div>
    );
  }
  return (
    <div className="space-y-2 p-2">
      {issues.map((issue) => (
        <IssueCard key={issue.id} issue={issue} onSelectSpan={onSelectSpan} selected={issue.span_id === selectedId} />
      ))}
    </div>
  );
}
