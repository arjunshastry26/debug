"""LangChain callback handler and LangGraph adapter."""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.retrievers import BaseRetriever
from langchain_core.tools import tool
from langchain_core.utils.function_calling import convert_to_openai_tool

import tracelens
from tracelens import TraceLens
from tracelens.integrations.langchain import TraceLensCallbackHandler
from tracelens.integrations.langgraph import instrument_graph


class ScriptedModel(BaseChatModel):
    """Returns a tool call on the first turn and text once a tool result is present."""

    tool_name: str = "multiply"
    tool_args: dict = {"a": 6, "b": 7}

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN201
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any) -> ChatResult:  # noqa: ANN001
        if any(m.type == "tool" for m in messages):
            message = AIMessage(content=f"The answer is {messages[-1].content}.")
        else:
            message = AIMessage(
                content="",
                tool_calls=[{"id": "call_1", "name": self.tool_name, "args": self.tool_args}],
            )
        message.usage_metadata = {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}
        message.response_metadata = {"model_name": "scripted-1", "finish_reason": "stop"}
        return ChatResult(generations=[ChatGeneration(message=message)])


@tool
def multiply(a: int, b: int) -> int:
    """Multiply two integers."""
    return a * b


@tool
def explode(reason: str) -> str:
    """Always fails."""
    raise ValueError(f"tool failed: {reason}")


class StaticRetriever(BaseRetriever):
    def _get_relevant_documents(self, query: str, *, run_manager=None):  # noqa: ANN001, ANN202
        return [
            Document(page_content="Passwords are reset from Settings > Security.", metadata={"id": "kb-1", "score": 0.82}),
            Document(page_content="Invoices are emailed monthly.", metadata={"id": "kb-2", "score": 0.31}),
        ]


def collect() -> tuple[TraceLens, list[dict]]:
    sent: list[dict] = []
    return TraceLens(transport=sent.append, background=False), sent


def by_name(payload):
    return {s["name"]: s for s in payload["spans"]}


def test_chat_model_and_tool_callbacks_create_trace():
    client, sent = collect()
    handler = TraceLensCallbackHandler(client, trace_name="lc_run")
    model = ScriptedModel().bind_tools([multiply])
    response = model.invoke(
        [SystemMessage("Be terse."), HumanMessage("What is 6*7?")], config={"callbacks": [handler]}
    )
    assert response.tool_calls
    assert len(sent) == 1 and sent[0]["trace"]["name"] == "lc_run"
    llm = sent[0]["spans"][0]
    assert llm["span_type"] == "llm_invocation"
    assert llm["llm"]["system_prompt"] == "Be terse."
    assert llm["llm"]["user_prompt"] == "What is 6*7?"
    assert llm["llm"]["tool_calls"][0]["arguments"] == {"a": 6, "b": 7}
    assert llm["llm"]["token_usage"]["total_tokens"] == 14
    assert llm["llm"]["available_tools"][0]["function"]["name"] == "multiply"
    assert llm["llm"]["response_metadata"]["finish_reason"] == "stop"

    multiply.invoke({"a": 6, "b": 7}, config={"callbacks": [handler]})
    tool_span = sent[-1]["spans"][0]
    assert tool_span["span_type"] == "tool_execution"
    assert tool_span["tool"]["arguments"] == {"a": 6, "b": 7}
    assert tool_span["tool"]["result"] == 42


def test_tool_error_and_retriever_inside_active_trace():
    client, sent = collect()
    handler = TraceLensCallbackHandler(client)
    with client.trace("manual") as trace:
        with trace.span("agent_step", "agent_decision") as step:
            with pytest.raises(ValueError):
                explode.invoke({"reason": "bad input"}, config={"callbacks": [handler]})
            StaticRetriever().invoke("reset password", config={"callbacks": [handler]})
    spans = by_name(sent[0])
    assert spans["explode"]["parent_span_id"] == str(step.id)
    assert spans["explode"]["status"] == "error"
    assert spans["explode"]["error"]["message"] == "tool failed: bad input"
    ret = spans["StaticRetriever"]
    assert ret["span_type"] == "retrieval" and ret["retrieval"]["query"] == "reset password"
    docs = ret["retrieval"]["documents"]
    assert [(d["document_id"], d["score"]) for d in docs] == [("kb-1", 0.82), ("kb-2", 0.31)]


def _build_graph(model_tool="multiply", args=None):
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode, tools_condition

    tools = [multiply, explode]
    model = ScriptedModel(tool_name=model_tool, tool_args=args or {"a": 6, "b": 7}).bind_tools(tools)

    def agent(state: MessagesState):
        with tracelens.span("prompt_construction") as span:
            messages = [SystemMessage("You are a calculator."), *state["messages"]]
            span.set_output([m.content for m in messages])
        return {"messages": [model.invoke(messages)]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)
    builder.add_edge("tools", "agent")
    return builder.compile()


def test_langgraph_adapter_records_nodes_and_nesting():
    client, sent = collect()
    graph = instrument_graph(
        _build_graph(), client, name="calc_agent",
        node_types={"agent": "agent_decision", "tools": "tool_execution"},
    )
    result = graph.invoke({"messages": [HumanMessage("6 times 7?")]})
    assert result["messages"][-1].content == "The answer is 42."
    payload = sent[-1]
    assert payload["trace"]["name"] == "calc_agent" and payload["trace"]["status"] == "success"
    spans = payload["spans"]
    ids = {s["id"]: s for s in spans}
    names = [s["name"] for s in spans]
    assert names.count("agent") == 2 and names.count("tools") == 1
    root = next(s for s in spans if s["parent_span_id"] is None)
    agents = [s for s in spans if s["name"] == "agent"]
    assert all(a["parent_span_id"] == root["id"] and a["span_type"] == "agent_decision" for a in agents)
    # manual spans inside node functions nest under the node span
    prompts = [s for s in spans if s["name"] == "prompt_construction"]
    assert len(prompts) == 2
    assert {p["parent_span_id"] for p in prompts} == {a["id"] for a in agents}
    llms = [s for s in spans if s["span_type"] == "llm_invocation"]
    assert len(llms) == 2 and {ids[l["parent_span_id"]]["name"] for l in llms} == {"agent"}
    tool_span = next(s for s in spans if s["name"] == "multiply")
    assert ids[tool_span["parent_span_id"]]["name"] == "tools"
    assert tool_span["tool"]["tool_call_id"] == "call_1"
    # hidden internal runs (routing, channel writes) are not recorded
    assert not any(n.startswith("_") or n.startswith("Channel") for n in names)
    assert str(graph.last_trace.id) == payload["trace"]["id"]
    router = next(s for s in spans if s["name"] == "tools_condition")
    assert router["output"] == "tools"


def test_langgraph_tool_failure_recorded():
    client, sent = collect()
    graph = instrument_graph(_build_graph("explode", {"reason": "nope"}), client, name="failing")
    graph.invoke({"messages": [HumanMessage("explode please")]})
    spans = sent[-1]["spans"]
    assert sent[-1]["trace"]["status"] == "success"  # ToolNode turned the error into a message
    tool_span = next(s for s in spans if s["name"] == "explode")
    assert tool_span["status"] == "error"
    assert "tool failed: nope" in tool_span["error"]["message"]


def test_langgraph_trace_ingested_by_backend(client):
    def send(payload):
        assert client.post("/api/v1/traces", json=payload).status_code == 201

    tl = TraceLens(transport=send, background=False)
    graph = instrument_graph(_build_graph(), tl, name="calc_agent",
                             node_types={"agent": "agent_decision"})
    graph.invoke({"messages": [HumanMessage("6 times 7?")]})
    trace_id = graph.last_trace.id
    graph_view = client.get(f"/api/v1/traces/{trace_id}/graph").json()
    assert len(graph_view["nodes"]) == len(graph.last_trace.spans)
    assert len(graph_view["root_ids"]) == 1
