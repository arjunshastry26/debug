"""LangGraph instrumentation.

    from tracelens.integrations.langgraph import instrument_graph

    graph = instrument_graph(builder.compile(), client, name="support_agent",
                             node_types={"agent": "agent_decision", "tools": "tool_execution"})
    result = graph.invoke({"messages": [...]})
    graph.last_trace.id   # -> open it in TraceLens

Every invocation becomes one trace. Graph nodes become spans (typed via
``node_types``), and model / tool / retriever calls made inside nodes are recorded
by :class:`TraceLensCallbackHandler` underneath the node that issued them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from typing import Any

from tracelens.client import TraceLens
from tracelens.integrations.langchain import TraceLensCallbackHandler
from tracelens.span import Trace


def _with_callbacks(config: Mapping[str, Any] | None, handler: TraceLensCallbackHandler,
                    run_name: str | None = None) -> dict[str, Any]:
    merged = dict(config or {})
    if run_name:
        merged.setdefault("run_name", run_name)
    callbacks = merged.get("callbacks")
    if callbacks is None:
        merged["callbacks"] = [handler]
    elif isinstance(callbacks, list):
        merged["callbacks"] = [*callbacks, handler]
    else:  # a CallbackManager
        manager = callbacks.copy()
        manager.add_handler(handler, inherit=True)
        merged["callbacks"] = manager
    return merged


class TracedGraph:
    """Wraps a compiled LangGraph so each run produces a TraceLens trace."""

    def __init__(
        self,
        graph: Any,
        client: TraceLens,
        *,
        name: str = "langgraph",
        node_types: Mapping[str, str] | None = None,
        metadata: Mapping[str, Any] | None = None,
        tags: list[str] | None = None,
        output_transform: Callable[[Any], Any] | None = None,
    ) -> None:
        self.graph = graph
        # Maps the graph result to the trace output (e.g. pick the final answer).
        self.output_transform = output_transform or (lambda result: result)
        self.client = client
        self.name = name
        self.node_types = dict(node_types or {})
        self.metadata = dict(metadata or {})
        self.tags = list(tags or [])
        self.last_trace: Trace | None = None

    def _trace(self, input: Any, trace_name: str | None, metadata: Mapping[str, Any] | None,
               tags: list[str] | None) -> Trace:
        return self.client.trace(
            trace_name or self.name,
            input=input,
            metadata={**self.metadata, **(metadata or {}), "instrumentation": "langgraph"},
            tags=[*self.tags, *(tags or [])],
        )

    def _handler(self) -> TraceLensCallbackHandler:
        return TraceLensCallbackHandler(self.client, node_types=self.node_types)

    def invoke(self, input: Any, config: Mapping[str, Any] | None = None, *, trace_name: str | None = None,
               metadata: Mapping[str, Any] | None = None, tags: list[str] | None = None, **kwargs: Any) -> Any:
        with self._trace(input, trace_name, metadata, tags) as trace:
            self.last_trace = trace
            result = self.graph.invoke(input, _with_callbacks(config, self._handler(), self.name), **kwargs)
            trace.set_output(self.output_transform(result))
            return result

    async def ainvoke(self, input: Any, config: Mapping[str, Any] | None = None, *, trace_name: str | None = None,
                      metadata: Mapping[str, Any] | None = None, tags: list[str] | None = None, **kwargs: Any) -> Any:
        async with self._trace(input, trace_name, metadata, tags) as trace:
            self.last_trace = trace
            result = await self.graph.ainvoke(input, _with_callbacks(config, self._handler(), self.name), **kwargs)
            trace.set_output(self.output_transform(result))
            return result

    def stream(self, input: Any, config: Mapping[str, Any] | None = None, *, trace_name: str | None = None,
               metadata: Mapping[str, Any] | None = None, tags: list[str] | None = None, **kwargs: Any) -> Iterator[Any]:
        with self._trace(input, trace_name, metadata, tags) as trace:
            self.last_trace = trace
            last = None
            for chunk in self.graph.stream(input, _with_callbacks(config, self._handler(), self.name), **kwargs):
                last = chunk
                yield chunk
            trace.set_output(self.output_transform(last))

    async def astream(self, input: Any, config: Mapping[str, Any] | None = None, *, trace_name: str | None = None,
                      metadata: Mapping[str, Any] | None = None, tags: list[str] | None = None,
                      **kwargs: Any) -> AsyncIterator[Any]:
        async with self._trace(input, trace_name, metadata, tags) as trace:
            self.last_trace = trace
            last = None
            async for chunk in self.graph.astream(input, _with_callbacks(config, self._handler(), self.name), **kwargs):
                last = chunk
                yield chunk
            trace.set_output(self.output_transform(last))

    def __getattr__(self, item: str) -> Any:
        return getattr(self.graph, item)


def instrument_graph(graph: Any, client: TraceLens, **kwargs: Any) -> TracedGraph:
    return TracedGraph(graph, client, **kwargs)
