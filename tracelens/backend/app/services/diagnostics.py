"""Deterministic execution failure detection.

Every issue is derived from recorded span data and carries the evidence it was based
on. Suggestions are fixed, rule-specific debugging directions; TraceLens never guesses
at the model's internal reasoning.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from app.models import Span, Trace
from app.schemas.read import DiagnosticIssue, TraceDiagnostics
from app.services.textmatch import contains_snippet, flatten_text, is_empty

TOLERANCE = timedelta(milliseconds=5)


def _base(span: Span) -> dict[str, Any]:
    return {
        "span_id": str(span.id),
        "span_name": span.name,
        "span_type": span.span_type,
        "status": span.status,
    }


def _err(span: Span) -> dict[str, Any]:
    error = span.error or {}
    out = {"error_type": error.get("type"), "error_message": error.get("message")}
    if error.get("stacktrace"):
        lines = str(error["stacktrace"]).strip().splitlines()
        out["stacktrace_tail"] = lines[-6:]
    return out


class _Collector:
    def __init__(self) -> None:
        self.issues: list[DiagnosticIssue] = []

    def add(
        self,
        issue_type: str,
        severity: str,
        span: Span | None,
        title: str,
        description: str,
        evidence: dict[str, Any],
        suggestion: str,
    ) -> None:
        span_part = str(span.id) if span is not None else "trace"
        self.issues.append(
            DiagnosticIssue(
                id=f"{issue_type}:{span_part}:{len(self.issues)}",
                issue_type=issue_type,
                severity=severity,
                span_id=span.id if span is not None else None,
                span_name=span.name if span is not None else None,
                title=title,
                description=description,
                evidence=evidence,
                suggestion=suggestion,
            )
        )


# --- provider error classification (keyword based, from the recorded message) -------

_LLM_ERROR_HINTS: list[tuple[tuple[str, ...], str]] = [
    (
        ("rate limit", "rate_limit", "429", "too many requests"),
        "The provider reported rate limiting. Check request volume and retry/backoff settings.",
    ),
    (
        ("context length", "context_length", "maximum context", "too many tokens", "token limit"),
        "The provider rejected the request size. Inspect the prompt and context in the Input "
        "tab to see what made it too long.",
    ),
    (
        ("401", "403", "api key", "api_key", "unauthorized", "authentication", "permission"),
        "The provider rejected the credentials. Verify the API key / endpoint configuration.",
    ),
    (
        ("timeout", "timed out", "deadline"),
        "The call timed out. Compare this span's duration with the client timeout setting.",
    ),
    (
        ("model_not_found", "model not found", "does not exist", "unknown model"),
        "The provider did not recognise the model name recorded in the Metadata tab.",
    ),
]


def _llm_hint(message: str | None) -> str:
    text = (message or "").lower()
    for needles, hint in _LLM_ERROR_HINTS:
        if any(n in text for n in needles):
            return hint
    return (
        "Read the recorded provider error and inspect the exact request (system prompt, "
        "messages, parameters) in the Input tab to reproduce the failing call."
    )


# --- schema helpers -----------------------------------------------------------------

_JSON_TYPES = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
    "null": type(None),
}


def validate_against_schema(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Minimal JSON-schema subset: type, required, properties, enum, items."""
    problems: list[str] = []
    expected = schema.get("type")
    if expected:
        types = expected if isinstance(expected, list) else [expected]
        py_types = tuple(t for name in types for t in _as_tuple(_JSON_TYPES.get(name, object)))
        ok = isinstance(value, py_types)
        if ok and isinstance(value, bool) and not any(t in ("boolean",) for t in types):
            ok = False  # bool is an int subclass; don't accept it as number/integer
        if not ok:
            problems.append(f"{path}: expected {'/'.join(types)}, got {type(value).__name__}")
            return problems
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value or value[key] is None:
                problems.append(f"{path}: missing required field '{key}'")
        for key, sub in (schema.get("properties") or {}).items():
            if key in value and value[key] is not None and isinstance(sub, dict):
                problems.extend(validate_against_schema(value[key], sub, f"{path}.{key}"))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            problems.extend(validate_against_schema(item, schema["items"], f"{path}[{index}]"))
    return problems


def _as_tuple(value: Any) -> tuple:
    return value if isinstance(value, tuple) else (value,)


def _tool_schemas(llm: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map tool name -> parameter schema from the tools offered to the model."""
    schemas: dict[str, dict[str, Any]] = {}
    for tool in llm.get("available_tools") or []:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") if isinstance(tool.get("function"), dict) else tool
        name = fn.get("name")
        if name:
            params = fn.get("parameters") or fn.get("args_schema") or fn.get("input_schema") or {}
            schemas[name] = params if isinstance(params, dict) else {}
    return schemas


def _missing_required(arguments: Any, schema: dict[str, Any]) -> list[str]:
    required = schema.get("required") or []
    if not required:
        return []
    if not isinstance(arguments, dict):
        return list(required)
    return [k for k in required if k not in arguments or is_empty(arguments[k])]


def _llm_inputs_text(span: Span) -> str:
    llm = span.llm or {}
    return flatten_text(
        [
            llm.get("system_prompt"),
            llm.get("user_prompt"),
            llm.get("context"),
            llm.get("messages"),
            span.input,
        ]
    )


def _response_text(span: Span) -> Any:
    llm = span.llm or {}
    output = span.output
    if isinstance(output, dict) and all(is_empty(v) for v in output.values()):
        output = None  # e.g. {"content": ""}
    for candidate in (llm.get("response_text"), llm.get("structured_output"), output):
        if not is_empty(candidate):
            return candidate
    return None


_SPECIFIC_ERROR_TYPES = {"llm_invocation", "tool_execution", "retrieval"}


# --- the rules ------------------------------------------------------------------------


def diagnose(
    trace: Trace,
    spans: Sequence[Span],
    *,
    low_score_threshold: float = 0.5,
    stale_after: timedelta = timedelta(minutes=5),
    now: datetime | None = None,
) -> TraceDiagnostics:
    now = now or datetime.now(timezone.utc)
    out = _Collector()
    ordered = sorted(spans, key=lambda s: (s.start_time, s.sequence))
    by_id = {s.id: s for s in ordered}
    trace_finished = trace.status in {"success", "error", "interrupted"}

    for span in ordered:
        llm = span.llm or {}
        tool = span.tool or {}

        # 1. failed LLM invocations
        if span.span_type == "llm_invocation" and span.status == "error":
            error = _err(span)
            out.add(
                "llm_invocation_failed",
                "error",
                span,
                f"LLM invocation '{span.name}' failed",
                f"The call to {llm.get('provider') or 'the provider'}"
                f"{' / ' + llm['model'] if llm.get('model') else ''} raised "
                f"{error['error_type'] or 'an error'}: {error['error_message'] or 'no message recorded'}",
                {**_base(span), **error, "model": llm.get("model"), "provider": llm.get("provider"),
                 "parameters": llm.get("parameters")},
                _llm_hint(error["error_message"]),
            )

        # 2. tool execution exceptions
        if span.span_type == "tool_execution" and (
            span.status == "error" or (tool.get("status") or "").lower() in {"error", "failed"}
        ):
            error = _err(span)
            tool_name = tool.get("name") or span.name
            producer = _find_tool_call_producer(ordered, span)
            evidence = {**_base(span), **error, "tool_name": tool_name,
                        "arguments": tool.get("arguments", span.input)}
            suggestion = (
                f"Reproduce by calling '{tool_name}' directly with the recorded arguments. "
                "The exception was raised inside the tool."
            )
            if producer is not None:
                evidence["arguments_produced_by_span"] = str(producer.id)
                suggestion += (
                    f" The arguments were emitted by LLM span '{producer.name}'; check whether "
                    "the values the model supplied are valid for this tool."
                )
            out.add(
                "tool_execution_exception",
                "error",
                span,
                f"Tool '{tool_name}' raised an exception",
                f"{error['error_type'] or 'Error'}: {error['error_message'] or 'no message recorded'}",
                evidence,
                suggestion,
            )

        # 3a. missing tool arguments against the tool's own contract
        if span.span_type == "tool_execution" and isinstance(tool.get("args_schema"), dict):
            missing = _missing_required(tool.get("arguments"), tool["args_schema"])
            if missing:
                out.add(
                    "missing_tool_arguments",
                    "error",
                    span,
                    f"Tool '{tool.get('name') or span.name}' called without required arguments",
                    f"Missing required argument(s): {', '.join(missing)}.",
                    {**_base(span), "missing": missing, "arguments": tool.get("arguments"),
                     "required": tool["args_schema"].get("required")},
                    "Find the step that produced these arguments (usually the preceding LLM "
                    "tool call) and compare its output with the tool's argument schema.",
                )

        if span.span_type == "llm_invocation":
            schemas = _tool_schemas(llm)
            for index, call in enumerate(llm.get("tool_calls") or []):
                name = call.get("name")
                # 4a. unparseable tool-call arguments
                raw = call.get("raw_arguments")
                if raw is not None:
                    try:
                        json.loads(raw)
                    except (TypeError, ValueError) as exc:
                        out.add(
                            "invalid_structured_output",
                            "error",
                            span,
                            f"Tool call '{name}' has malformed JSON arguments",
                            f"The model emitted arguments that are not valid JSON ({exc}).",
                            {**_base(span), "tool_call_index": index, "tool_name": name,
                             "raw_arguments": raw},
                            "Inspect the raw model response. Consider constrained/structured "
                            "output modes or argument repair before executing the tool.",
                        )
                        continue
                # 3b. tool call missing required args per the schema offered to the model
                if name in schemas:
                    missing = _missing_required(call.get("arguments"), schemas[name])
                    if missing:
                        out.add(
                            "missing_tool_arguments",
                            "error",
                            span,
                            f"Model called '{name}' without required arguments",
                            f"Tool call #{index} omits required argument(s): {', '.join(missing)}.",
                            {**_base(span), "tool_call_index": index, "tool_name": name,
                             "arguments": call.get("arguments"), "missing": missing,
                             "required": schemas[name].get("required")},
                            "Compare the user prompt/context with the tool schema the model "
                            "received: the value may be absent from the input the model saw.",
                        )
                elif schemas and name:
                    out.add(
                        "unknown_tool_selected",
                        "error",
                        span,
                        f"Model selected unknown tool '{name}'",
                        f"'{name}' is not among the tools offered to the model "
                        f"({', '.join(sorted(schemas))}).",
                        {**_base(span), "tool_name": name, "available_tools": sorted(schemas)},
                        "Check the tool names/descriptions passed to the model in the Input tab.",
                    )

            # 5. empty model responses
            if span.status == "success" and not llm.get("tool_calls") and _response_text(span) is None:
                out.add(
                    "empty_model_response",
                    "error",
                    span,
                    f"LLM '{span.name}' returned an empty response",
                    "The invocation succeeded but produced no text, structured output or tool calls.",
                    {**_base(span), "raw_response": llm.get("raw_response"),
                     "finish_reason": (llm.get("response_metadata") or {}).get("finish_reason"),
                     "token_usage": llm.get("token_usage")},
                    "Check finish_reason and token usage in the raw response (e.g. length limits "
                    "or content filtering), and the prompt sent to the model.",
                )

        # 4b. structured output against a declared schema
        schema = llm.get("output_schema") or (span.attributes or {}).get("output_schema")
        if isinstance(schema, dict) and span.status == "success":
            value = llm.get("structured_output", span.output) if llm else span.output
            parse_error = None
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError as exc:
                    parse_error = str(exc)
            problems = [f"not valid JSON: {parse_error}"] if parse_error else validate_against_schema(value, schema)
            if problems:
                out.add(
                    "invalid_structured_output",
                    "error",
                    span,
                    f"'{span.name}' output does not match its declared schema",
                    "; ".join(problems[:5]),
                    {**_base(span), "problems": problems, "output": value, "schema": schema},
                    "Compare the Output tab with the schema. The next step consuming this output "
                    "may fail or silently misbehave.",
                )

        # 6. retrieval failures
        if span.span_type == "retrieval":
            _retrieval_rules(out, span, ordered, low_score_threshold)

        # 7b. explicit context requirement
        if span.span_type == "llm_invocation" and (span.attributes or {}).get("requires_context"):
            if is_empty(llm.get("context")):
                out.add(
                    "missing_context",
                    "error",
                    span,
                    f"LLM '{span.name}' ran without required context",
                    "This invocation is marked as requiring context, but no context was recorded.",
                    {**_base(span), "context": llm.get("context")},
                    "Inspect the context-construction step preceding this call.",
                )

        # 2b. failures of other operations (validation steps, decisions, custom code).
        # Exceptions that merely propagated through this span from a child are skipped:
        # the child that raised them is reported instead.
        if span.status == "error" and span.span_type not in _SPECIFIC_ERROR_TYPES:
            error = span.error or {}
            origin = (error.get("attributes") or {}).get("origin_span_id")
            if not origin or origin == str(span.id) or origin not in {str(k) for k in by_id}:
                details = _err(span)
                attrs = {k: v for k, v in (error.get("attributes") or {}).items() if k != "origin_span_id"}
                out.add(
                    "operation_failed",
                    "error",
                    span,
                    f"{span.span_type.replace('_', ' ').capitalize()} '{span.name}' failed",
                    f"{details['error_type'] or 'Error'}: {details['error_message'] or 'no message recorded'}",
                    {**_base(span), **details, **({"error_attributes": attrs} if attrs else {}),
                     "input": span.input, "output": span.output},
                    "Compare this step's Input with its Output and the error above; the Compare tab "
                    "shows what the previous operation handed to it.",
                )

        # 8. interrupted executions
        if span.status == "interrupted":
            out.add(
                "interrupted_execution",
                "error",
                span,
                f"'{span.name}' was interrupted",
                "The operation was cancelled or interrupted before completing.",
                {**_base(span), **_err(span)},
                "Check what cancelled the run (timeouts, user cancellation, process shutdown).",
            )
        elif span.status == "running":
            age = now - span.start_time
            if trace_finished or age > stale_after:
                out.add(
                    "interrupted_execution",
                    "error",
                    span,
                    f"'{span.name}' never finished",
                    "The span started but no completion was recorded"
                    + (" although the trace finished." if trace_finished else f" after {int(age.total_seconds())}s."),
                    {**_base(span), "start_time": span.start_time.isoformat(),
                     "trace_status": trace.status},
                    "The process may have crashed or the span was not closed. Look at the last "
                    "events recorded on this span and its children.",
                )

        # 9. parent/child consistency
        if span.parent_span_id is not None:
            parent = by_id.get(span.parent_span_id)
            if parent is None:
                out.add(
                    "invalid_parent_child",
                    "warning",
                    span,
                    f"'{span.name}' references a missing parent",
                    f"parent_span_id {span.parent_span_id} does not exist in this trace.",
                    {**_base(span), "parent_span_id": str(span.parent_span_id)},
                    "The parent span was never ingested (lost export or wrong trace id). It is "
                    "shown as a root in the graph.",
                )
            else:
                problems = []
                if span.start_time + TOLERANCE < parent.start_time:
                    problems.append("child starts before its parent")
                if parent.end_time and span.end_time and span.end_time > parent.end_time + TOLERANCE:
                    problems.append("child ends after its parent")
                if parent.status in {"success", "error"} and span.status == "running":
                    problems.append("parent finished while child is still running")
                if problems:
                    out.add(
                        "invalid_parent_child",
                        "warning",
                        span,
                        f"'{span.name}' is inconsistent with parent '{parent.name}'",
                        "; ".join(problems) + ".",
                        {**_base(span), "parent_span_id": str(parent.id),
                         "parent_start": parent.start_time.isoformat(),
                         "parent_end": parent.end_time.isoformat() if parent.end_time else None,
                         "child_start": span.start_time.isoformat(),
                         "child_end": span.end_time.isoformat() if span.end_time else None},
                        "Usually caused by context propagation errors (a span attached to the "
                        "wrong parent, e.g. across threads or async tasks).",
                    )

    _cycle_rule(out, ordered, by_id)

    severity_rank = {"error": 0, "warning": 1}
    order_index = {s.id: i for i, s in enumerate(ordered)}
    out.issues.sort(
        key=lambda i: (order_index.get(i.span_id, -1) if i.span_id else -1, severity_rank[i.severity])
    )
    return TraceDiagnostics(
        trace_id=trace.id,
        issues=out.issues,
        error_count=sum(1 for i in out.issues if i.severity == "error"),
        warning_count=sum(1 for i in out.issues if i.severity == "warning"),
    )


def _find_tool_call_producer(ordered: Sequence[Span], tool_span: Span) -> Span | None:
    tool = tool_span.tool or {}
    name = tool.get("name") or tool_span.name
    call_id = tool.get("tool_call_id")
    best = None
    for span in ordered:
        if span.start_time > tool_span.start_time:
            break
        if span.span_type != "llm_invocation":
            continue
        for call in (span.llm or {}).get("tool_calls") or []:
            if (call_id and call.get("id") == call_id) or (not call_id and call.get("name") == name):
                best = span
    return best


def _retrieval_rules(
    out: _Collector, span: Span, ordered: Sequence[Span], default_threshold: float
) -> None:
    details = span.retrieval or {}
    docs = list(span.documents)
    threshold = details.get("score_threshold") or default_threshold
    base = {**_base(span), "query": details.get("search_query") or details.get("query") or span.input}

    if span.status == "error":
        out.add(
            "failed_retrieval",
            "error",
            span,
            f"Retrieval '{span.name}' failed",
            f"{_err(span)['error_type'] or 'Error'}: {_err(span)['error_message'] or 'no message'}",
            {**base, **_err(span)},
            "Check the vector store / retriever availability and the query that was sent.",
        )
        return
    if span.status != "success":
        return
    if not docs:
        out.add(
            "failed_retrieval",
            "warning",
            span,
            f"Retrieval '{span.name}' returned no documents",
            "The retriever completed but no documents were recorded.",
            {**base, "document_count": 0},
            "Inspect the search query: it may not match the indexed content, or filters may "
            "exclude everything. Any answer generated after this step had no retrieved evidence.",
        )
        return
    empty = [d.document_id for d in docs if is_empty(d.content)]
    if empty:
        out.add(
            "failed_retrieval",
            "warning",
            span,
            f"Retrieval '{span.name}' returned empty documents",
            f"{len(empty)} of {len(docs)} retrieved document(s) have no content.",
            {**base, "empty_document_ids": empty},
            "Check the ingestion/chunking of these documents in the index.",
        )
    scored = [d for d in docs if d.score is not None]
    if scored and all(d.score < threshold for d in scored):  # type: ignore[operator]
        out.add(
            "low_score_retrieval",
            "warning",
            span,
            f"All retrieval scores below {threshold}",
            f"Best score was {max(d.score for d in scored):.3f}; none reached the threshold {threshold}.",  # type: ignore[type-var]
            {**base, "scores": {d.document_id: d.score for d in scored}, "threshold": threshold},
            "The index may not contain relevant content for this query, or the search query "
            "may have drifted from the user's question. Compare user query and search query.",
        )

    # 7a. retrieved but not passed to the model
    recorded = [d for d in docs if d.used_in_context is not None]
    if recorded:
        if all(d.used_in_context is False for d in recorded):
            out.add(
                "missing_context",
                "warning",
                span,
                "Retrieved documents were not passed to the model",
                "Every retrieved document is marked as not included in the LLM context.",
                {**base, "document_ids": [d.document_id for d in recorded]},
                "Inspect the context-construction step: filtering or truncation dropped all documents.",
            )
        return
    llms = [
        s for s in ordered
        if s.span_type == "llm_invocation" and s.start_time >= span.start_time and s.id != span.id
    ]
    if not llms:
        return
    haystack = " ".join(_llm_inputs_text(s) for s in llms)
    found = [d.document_id for d in docs if contains_snippet(haystack, d.content) or d.document_id.lower() in haystack]
    if not found and any(not is_empty(d.content) for d in docs):
        out.add(
            "missing_context",
            "warning",
            span,
            "Retrieved documents do not appear in any later LLM input",
            f"None of the {len(docs)} retrieved documents' text was found in the prompts/context "
            f"of the {len(llms)} subsequent LLM invocation(s).",
            {**base, "document_ids": [d.document_id for d in docs],
             "llm_span_ids": [str(s.id) for s in llms]},
            "Open the LLM span's Context viewer and compare it with the retrieved chunks.",
        )


def _cycle_rule(out: _Collector, ordered: Sequence[Span], by_id: dict) -> None:
    reported: set = set()
    for span in ordered:
        seen = [span.id]
        current = span.parent_span_id
        while current is not None and current in by_id:
            if current in seen:
                cycle = seen[seen.index(current):]
                key = frozenset(cycle)
                if key not in reported:
                    reported.add(key)
                    out.add(
                        "invalid_parent_child",
                        "error",
                        span,
                        "Parent/child cycle detected",
                        f"Spans form a cycle of length {len(cycle)} through parent_span_id.",
                        {**_base(span), "cycle": [str(i) for i in cycle]},
                        "Span ids are being reused or parents assigned incorrectly by the instrumentation.",
                    )
                break
            seen.append(current)
            current = by_id[current].parent_span_id
