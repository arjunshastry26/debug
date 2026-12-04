"""LangChain instrumentation: a callback handler that records runs as TraceLens spans.

    from tracelens.integrations.langchain import TraceLensCallbackHandler

    handler = TraceLensCallbackHandler(client)
    chain.invoke(inputs, config={"callbacks": [handler]})

* chat models / LLMs  -> ``llm_invocation`` spans (prompts, messages, parameters,
  tool calls, raw response, token usage, provider metadata)
* tools               -> ``tool_execution`` spans (name, arguments, result, errors)
* retrievers          -> ``retrieval`` spans (query, documents, scores)
* chains / graph nodes -> ``custom`` spans (or a type from ``node_types``)

If a TraceLens trace is already active (``with client.trace(...)``) runs are recorded
inside it; otherwise the handler starts a trace for every top-level run.

While a chain/node run is active its span is made the *current* TraceLens span, so
spans created manually inside node functions (``tracelens.span(...)``) nest under it.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

from tracelens import context as ctx
from tracelens.client import TraceLens
from tracelens.serialize import to_jsonable
from tracelens.span import Span, Trace, error_info
from tracelens.types import Status

HIDDEN_TAG = "langsmith:hidden"
_ROLE = {"system": "system", "human": "user", "ai": "assistant", "tool": "tool", "function": "function"}


def message_to_dict(message: Any) -> dict[str, Any]:
    if isinstance(message, Mapping):
        return dict(message)
    role = _ROLE.get(getattr(message, "type", ""), getattr(message, "type", "unknown"))
    out: dict[str, Any] = {"role": role, "content": to_jsonable(getattr(message, "content", None))}
    for attr in ("name", "tool_call_id"):
        value = getattr(message, attr, None)
        if value:
            out[attr] = value
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        out["tool_calls"] = to_jsonable(tool_calls)
    return out


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p.get("text", "") if isinstance(p, Mapping) else str(p) for p in content]
        return "".join(parts)
    return "" if content is None else str(content)


def _is_interrupt(error: BaseException) -> bool:
    return "Interrupt" in type(error).__name__ or "BubbleUp" in type(error).__name__


class _Run:
    __slots__ = ("span", "trace", "owns_trace", "prev_trace", "prev_span", "activated")

    def __init__(self, span: Span | None, trace: Trace, owns_trace: bool) -> None:
        self.span = span
        self.trace = trace
        self.owns_trace = owns_trace
        self.prev_trace: Trace | None = None
        self.prev_span: Span | None = None
        self.activated = False


class TraceLensCallbackHandler(BaseCallbackHandler):
    """Record LangChain / LangGraph runs as TraceLens spans."""

    run_inline = True  # run in the caller's context so context propagation works
    raise_error = False

    def __init__(
        self,
        client: TraceLens | None = None,
        *,
        trace_name: str | None = None,
        node_types: Mapping[str, str] | None = None,
        capture_chains: bool = True,
        activate_chain_context: bool = True,
        trace_metadata: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__()
        self.client = client
        self.trace_name = trace_name
        self.node_types = dict(node_types or {})
        self.capture_chains = capture_chains
        self.activate_chain_context = activate_chain_context
        self.trace_metadata = dict(trace_metadata or {})
        self._runs: dict[uuid.UUID, _Run] = {}
        # run_id -> nearest recorded ancestor (for hidden/skipped runs)
        self._aliases: dict[uuid.UUID, uuid.UUID | None] = {}
        self._lock = threading.RLock()
        self.traces: list[Trace] = []

    # ------------------------------------------------------------------ plumbing
    def _resolve_parent(self, parent_run_id: uuid.UUID | None) -> _Run | None:
        seen = 0
        while parent_run_id is not None and seen < 1000:
            if parent_run_id in self._runs:
                return self._runs[parent_run_id]
            parent_run_id = self._aliases.get(parent_run_id)
            seen += 1
        return None

    def _start(
        self,
        run_id: uuid.UUID,
        parent_run_id: uuid.UUID | None,
        name: str,
        span_type: str,
        inputs: Any,
        metadata: Mapping[str, Any] | None,
        tags: Sequence[str] | None,
        activate: bool = False,
    ) -> Span | None:
        with self._lock:
            parent_run = self._resolve_parent(parent_run_id)
            current = ctx.current_span()
            trace: Trace | None
            parent_span: Span | None
            owns = False
            if parent_run is not None:
                trace, parent_span = parent_run.trace, parent_run.span
                # Prefer a manually created span opened *inside* the parent run.
                if current is not None and current.trace is trace and _descends(current, parent_span):
                    parent_span = current
            else:
                trace = ctx.current_trace()
                parent_span = current if current is not None and current.trace is trace else None
                if trace is None:
                    if self.client is None:
                        return None
                    trace = self.client.trace(
                        self.trace_name or name,
                        input=inputs,
                        metadata={**self.trace_metadata, "instrumentation": "langchain"},
                    )
                    trace.start()
                    owns = True
                    self.traces.append(trace)
            span = trace.span(name, span_type, parent=parent_span)
            if parent_span is None and trace.remote_parent_id is None:
                span.parent_id = None
            if inputs is not None:
                span.set_input(inputs)
            meta = {k: v for k, v in (metadata or {}).items() if not k.startswith("tracelens_")}
            if meta:
                span.set_metadata(**meta)
            if tags:
                span.set_metadata(tags=list(tags))
            span.set_metadata(langchain_run_id=str(run_id))
            span.start()
            run = _Run(span, trace, owns)
            if activate and self.activate_chain_context:
                run.prev_trace, run.prev_span = ctx.current_trace(), ctx.current_span()
                ctx.set_current(trace, span)
                run.activated = True
            self._runs[run_id] = run
            return span

    def _finish(
        self,
        run_id: uuid.UUID,
        output: Any = None,
        error: BaseException | None = None,
        set_output: bool = True,
    ) -> Span | None:
        with self._lock:
            run = self._runs.pop(run_id, None)
            self._aliases.pop(run_id, None)
        if run is None or run.span is None:
            return None
        span = run.span
        if error is not None:
            span.record_exception(
                error, status=Status.INTERRUPTED.value if _is_interrupt(error) else Status.ERROR.value
            )
        elif set_output:
            span.set_output(output)
        span.end()
        if run.activated:
            ctx.set_current(run.prev_trace, run.prev_span)
        if run.owns_trace:
            if error is not None:
                run.trace.set_status(Status.INTERRUPTED.value if _is_interrupt(error) else Status.ERROR.value)
                run.trace.set_metadata(error=error_info(error))
            else:
                run.trace.set_output(output)
            run.trace.end()
        return span

    def _skip(self, run_id: uuid.UUID, parent_run_id: uuid.UUID | None) -> None:
        with self._lock:
            self._aliases[run_id] = parent_run_id

    # ------------------------------------------------------------------ chains
    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):  # noqa: ANN001, ANN201
        name = kwargs.get("name") or (serialized or {}).get("name") or _id_name(serialized) or "chain"
        metadata = metadata or {}
        hidden = HIDDEN_TAG in (tags or [])
        has_parent = self._resolve_parent(parent_run_id) is not None
        if hidden or (not self.capture_chains and has_parent):
            self._skip(run_id, parent_run_id)
            return
        # ``langgraph_node`` is inherited by every run nested inside a node, so a run is
        # the node itself only when its own name matches.
        is_node = metadata.get("langgraph_node") == name
        span_type = self.node_types.get(name, "custom")
        span = self._start(run_id, parent_run_id, name, span_type, inputs, metadata, tags, activate=True)
        if span is not None:
            span.set_metadata(kind="langgraph_node" if is_node else "chain")

    def on_chain_end(self, outputs, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        self._finish(run_id, outputs)

    def on_chain_error(self, error, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        self._finish(run_id, error=error)

    # ------------------------------------------------------------------ models
    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):  # noqa: ANN001, ANN201
        flat = [m for batch in messages for m in batch]
        name = kwargs.get("name") or _id_name(serialized) or "chat_model"
        span = self._start(run_id, parent_run_id, name, "llm_invocation", None, metadata, tags)
        if span is None:
            return
        msgs = [message_to_dict(m) for m in flat]
        system = "\n\n".join(_text(m["content"]) for m in msgs if m["role"] == "system") or None
        humans = [m for m in msgs if m["role"] == "user"]
        user_prompt = _text(humans[-1]["content"]) if humans else None
        last_human = humans[-1] if humans else None
        context = (metadata or {}).get("tracelens_context")
        if context is None:
            context = [m for m in msgs if m["role"] != "system" and m is not last_human] or None
        span.set_input({"messages": msgs})
        self._record_model_request(span, serialized, kwargs, metadata, system, user_prompt, context, msgs)

    def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):  # noqa: ANN001, ANN201
        name = kwargs.get("name") or _id_name(serialized) or "llm"
        span = self._start(run_id, parent_run_id, name, "llm_invocation", {"prompts": prompts}, metadata, tags)
        if span is None:
            return
        self._record_model_request(
            span, serialized, kwargs, metadata, None, prompts[-1] if prompts else None,
            (metadata or {}).get("tracelens_context"), None,
        )

    def _record_model_request(self, span, serialized, kwargs, metadata, system, user_prompt, context, msgs):  # noqa: ANN001, ANN202
        metadata = metadata or {}
        params = dict(kwargs.get("invocation_params") or {})
        tools = params.pop("tools", None)
        model = (
            metadata.get("ls_model_name")
            or params.get("model")
            or params.get("model_name")
            or ((serialized or {}).get("kwargs") or {}).get("model_name")
        )
        provider = metadata.get("ls_provider") or params.get("_type")
        params = {k: v for k, v in params.items() if not k.startswith("_")}
        span.record_llm(
            model=model,
            provider=provider,
            system_prompt=system,
            user_prompt=user_prompt,
            context=context,
            messages=msgs,
            parameters=params or None,
            available_tools=tools,
            is_mock=bool(metadata.get("tracelens_mock")) or None,
        )

    def on_llm_end(self, response, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._runs.get(run_id)
        if run is None or run.span is None:
            return
        span = run.span
        generations = [g for batch in (response.generations or []) for g in batch]
        first = generations[0] if generations else None
        message = getattr(first, "message", None)
        text = _text(getattr(message, "content", None)) if message is not None else (getattr(first, "text", "") or "")
        tool_calls: list[dict[str, Any]] = []
        if message is not None:
            for call in getattr(message, "tool_calls", None) or []:
                tool_calls.append({"id": call.get("id"), "name": call.get("name"), "args": call.get("args")})
            for call in getattr(message, "invalid_tool_calls", None) or []:
                tool_calls.append({"id": call.get("id"), "name": call.get("name") or "unknown",
                                   "args": None, "raw_arguments": call.get("args") or ""})
        usage = getattr(message, "usage_metadata", None) or (response.llm_output or {}).get("token_usage")
        response_metadata = getattr(message, "response_metadata", None) or (response.llm_output or None)
        span.record_llm(
            response_text=text,
            tool_calls=tool_calls or None,
            raw_response=to_jsonable(message if message is not None else first),
            token_usage=dict(usage) if usage else None,
            response_metadata=dict(response_metadata) if response_metadata else None,
            model=(response_metadata or {}).get("model_name") if isinstance(response_metadata, Mapping) else None,
        )
        output: dict[str, Any] = {"content": text}
        if tool_calls:
            output["tool_calls"] = tool_calls
        self._finish(run_id, output)

    def on_llm_error(self, error, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        self._finish(run_id, error=error)

    # ------------------------------------------------------------------ tools
    def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, tags=None, metadata=None, inputs=None, **kwargs):  # noqa: ANN001, ANN201
        name = kwargs.get("name") or (serialized or {}).get("name") or "tool"
        arguments: Any = inputs
        if arguments is None:
            try:
                arguments = json.loads(input_str)
            except (TypeError, ValueError):
                arguments = input_str
        span = self._start(run_id, parent_run_id, name, "tool_execution", arguments, metadata, tags, activate=True)
        if span is not None:
            span.record_tool(name, arguments=arguments, tool_call_id=kwargs.get("tool_call_id"))

    def on_tool_end(self, output, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._runs.get(run_id)
        if run is None or run.span is None:
            return
        content = getattr(output, "content", output)
        status = getattr(output, "status", None)
        run.span.record_tool(run.span.tool["name"] if run.span.tool else run.span.name, result=content,
                             status=status or "success")
        if status == "error":
            run.span.set_error(_text(content), type="ToolError")
        self._finish(run_id, content)

    def on_tool_error(self, error, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._runs.get(run_id)
        if run is not None and run.span is not None and run.span.tool:
            run.span.record_tool(run.span.tool["name"], status="error")
        self._finish(run_id, error=error)

    # ------------------------------------------------------------------ retrievers
    def on_retriever_start(self, serialized, query, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):  # noqa: ANN001, ANN201
        name = kwargs.get("name") or _id_name(serialized) or "retriever"
        span = self._start(run_id, parent_run_id, name, "retrieval", {"query": query}, metadata, tags, activate=True)
        if span is not None:
            span.record_retrieval(query=query, vector_store=(metadata or {}).get("ls_vector_store_provider"))

    def on_retriever_end(self, documents, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._runs.get(run_id)
        if run is None or run.span is None:
            return
        run.span.record_retrieval(documents=documents)
        self._finish(run_id, {"document_count": len(documents)})

    def on_retriever_error(self, error, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        self._finish(run_id, error=error)

    # ------------------------------------------------------------------ misc
    def on_custom_event(self, name, data, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._resolve_parent(run_id)
        if run is not None and run.span is not None:
            run.span.add_event(name, data=data)

    def on_agent_action(self, action, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._resolve_parent(run_id)
        if run is not None and run.span is not None:
            run.span.add_event("agent_action", tool=getattr(action, "tool", None),
                               tool_input=getattr(action, "tool_input", None), log=getattr(action, "log", None))

    def on_agent_finish(self, finish, *, run_id, **kwargs):  # noqa: ANN001, ANN201
        run = self._resolve_parent(run_id)
        if run is not None and run.span is not None:
            run.span.add_event("agent_finish", return_values=getattr(finish, "return_values", None))


def _id_name(serialized: Mapping[str, Any] | None) -> str | None:
    ident = (serialized or {}).get("id")
    if isinstance(ident, list) and ident:
        return str(ident[-1])
    return None


def _descends(span: Span, ancestor: Span | None) -> bool:
    if ancestor is None:
        return False
    node: Span | None = span
    depth = 0
    while node is not None and depth < 10_000:
        if node is ancestor:
            return True
        node = node.parent
        depth += 1
    return False
