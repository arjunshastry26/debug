"""TraceLens demo: a LangGraph support agent instrumented end to end.

    python demo/agent.py --scenario all              # deterministic mock model (default)
    python demo/agent.py --scenario order --live     # stream spans into an open debugger
    python demo/agent.py --provider openai --question "How do I reset my password?"
    python demo/agent.py --provider groq --scenario all    # needs GROQ_API_KEY
    python demo/agent.py --provider local --base-url http://localhost:11434/v1 --model llama3.1

Execution flow (every step is recorded as a span):

    receive_input -> agent -> [tools -> agent]* -> finalize

* receive_input : user_input span
* agent         : prompt_construction, llm_invocation (LangChain callback), agent_decision
                  (validated against a JSON schema) and tool_selection (argument validation)
* tools         : tool_execution spans; the knowledge-base tool adds embedding, retrieval
                  (documents + similarity scores) and score filtering spans
* finalize      : final_generation span
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Annotated, Any, TypedDict

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "sdk", ROOT):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402
from langgraph.graph.message import add_messages  # noqa: E402
from langgraph.prebuilt import ToolNode  # noqa: E402

import tracelens  # noqa: E402
from tracelens import TraceLens  # noqa: E402
from tracelens.integrations.langgraph import TracedGraph, instrument_graph  # noqa: E402

from demo.providers import get_chat_model  # noqa: E402
from demo.tools import TOOLS, TOOLS_BY_NAME, tool_schema  # noqa: E402

SYSTEM_PROMPT = (
    "You are the Nimbus customer-support assistant.\n"
    "- Use get_order_status for questions about an order (requires the numeric order_id).\n"
    "- Use calculator for arithmetic.\n"
    "- Use search_knowledge_base for product, account and policy questions.\n"
    "Answer only from tool results. If they contain nothing relevant, say so."
)

DECISION_SCHEMA = {
    "type": "object",
    "required": ["action"],
    "properties": {
        "action": {"enum": ["use_tool", "answer"]},
        "tool": {"type": "string"},
        "arguments": {"type": "object"},
        "answer": {"type": "string"},
    },
}

SCENARIOS: dict[str, str] = {
    "order": "Where is my order 1042?",
    "password": "How do I reset my password?",
    "calculator": "What is 17.5% of 2340?",
    "tool_error": "Can you check order 9999 for me?",
    "low_retrieval": "Does the warranty cover deliveries to Mars colonies?",
    "missing_args": "Can you check my order status?",
    "empty_response": "Translate our return policy into Klingon.",
}


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    question: str
    final_answer: str | None


def _role(message: Any) -> str:
    return {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}.get(message.type, message.type)


def build_agent(model, model_info: dict[str, Any]):  # noqa: ANN001, ANN201
    bound = model.bind_tools(TOOLS)
    is_mock = bool(model_info.get("is_mock"))

    def receive_input(state: AgentState) -> dict:
        with tracelens.span("user_query", "user_input", input=state["question"]) as span:
            span.set_output({"question": state["question"]})
        return {"messages": [HumanMessage(state["question"])]}

    def agent(state: AgentState) -> dict:
        turn = sum(1 for m in state["messages"] if m.type == "ai") + 1
        with tracelens.span("prompt_construction") as span:
            messages = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
            tool_context = [str(m.content) for m in state["messages"] if m.type == "tool"]
            span.set_input({"turn": turn, "history": [{"role": _role(m), "content": m.content} for m in state["messages"]]})
            span.set_output({"system_prompt": SYSTEM_PROMPT, "context": tool_context,
                             "messages": [{"role": _role(m), "content": m.content} for m in messages]})

        response: AIMessage = bound.invoke(
            messages,
            config={"run_name": f"{model_info['model']} (turn {turn})",
                    "metadata": {"tracelens_mock": is_mock, "tracelens_context": tool_context or None}},
        )

        with tracelens.span("agent_decision", metadata={"output_schema": DECISION_SCHEMA}) as span:
            span.set_input({"content": response.content, "tool_calls": response.tool_calls})
            if response.tool_calls:
                call = response.tool_calls[0]
                decision = {"action": "use_tool", "tool": call["name"], "arguments": call["args"]}
            else:
                decision = {"action": "answer", "answer": str(response.content)}
            span.set_output(decision)

        if response.tool_calls:
            with tracelens.span("tool_selection") as span:
                checks = []
                for call in response.tool_calls:
                    known = call["name"] in TOOLS_BY_NAME
                    required = tool_schema(call["name"]).get("required", []) if known else []
                    missing = [r for r in required if r not in (call.get("args") or {})]
                    checks.append({"tool": call["name"], "arguments": call.get("args"), "known_tool": known,
                                   "missing_arguments": missing, "valid": known and not missing})
                span.set_input(response.tool_calls)
                span.set_output(checks)
                invalid = [c for c in checks if not c["valid"]]
                if invalid:
                    problem = invalid[0]
                    reason = ("unknown tool" if not problem["known_tool"]
                              else f"missing required argument(s): {', '.join(problem['missing_arguments'])}")
                    span.set_error(f"{problem['tool']}: {reason}", type="ToolArgumentValidationError",
                                   tool=problem["tool"], missing=problem["missing_arguments"])
        return {"messages": [response]}

    def route_after_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        return "tools" if getattr(last, "tool_calls", None) else "finalize"

    def finalize(state: AgentState) -> dict:
        last = state["messages"][-1]
        with tracelens.span("final_response", "final_generation", input={"model_output": last.content}) as span:
            answer = str(last.content).strip()
            if not answer:
                answer = "I'm sorry, I wasn't able to produce an answer."
                span.add_event("fallback_answer_used", reason="model returned empty content")
            span.set_output(answer)
        return {"final_answer": answer}

    builder = StateGraph(AgentState)
    builder.add_node("receive_input", receive_input)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "receive_input")
    builder.add_edge("receive_input", "agent")
    builder.add_conditional_edges("agent", route_after_agent, {"tools": "tools", "finalize": "finalize"})
    builder.add_edge("tools", "agent")
    builder.add_edge("finalize", END)
    return builder.compile()


def make_traced_agent(client: TraceLens, provider: str = "mock", model: str | None = None,
                      base_url: str | None = None, latency_scale: float = 1.0) -> tuple[TracedGraph, dict]:
    chat_model, info = get_chat_model(provider, model, base_url, latency_scale)
    graph = instrument_graph(
        build_agent(chat_model, info),
        client,
        name="support_agent",
        metadata={"execution_mode": info["provider"], "model": info["model"], "agent": "nimbus-support"},
        tags=["demo"],
        output_transform=lambda result: result.get("final_answer") if isinstance(result, dict) else result,
    )
    return graph, info


def run_question(graph: TracedGraph, question: str, scenario: str = "custom") -> tuple[str, str]:
    """Run one question. Returns (trace_id, final answer)."""
    result = graph.invoke(
        {"question": question, "messages": [], "final_answer": None},
        trace_name=f"support_agent:{scenario}",
        metadata={"scenario": scenario},
        tags=[scenario],
    )
    assert graph.last_trace is not None
    return str(graph.last_trace.id), result.get("final_answer") or ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", default="all", choices=[*SCENARIOS, "all"])
    parser.add_argument("--question", help="ask a custom question instead of a scenario")
    parser.add_argument("--provider", default=os.getenv("DEMO_PROVIDER", "mock"), choices=["mock", "openai", "groq", "local"])
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--endpoint", default=os.getenv("TRACELENS_ENDPOINT", "http://localhost:8000"))
    parser.add_argument("--ui-url", default=os.getenv("TRACELENS_UI_URL", "http://localhost:5173"))
    parser.add_argument("--live", action="store_true", help="stream spans as they start/finish")
    parser.add_argument("--fast", action="store_true", help="disable simulated mock latency")
    parser.add_argument("--traceback", action="store_true", help="print full Python tracebacks of failed runs")
    args = parser.parse_args(argv)

    client = TraceLens(endpoint=args.endpoint, application="nimbus-support-demo",
                       mode="live" if args.live else "batch")
    graph, info = make_traced_agent(client, args.provider, args.model, args.base_url,
                                    latency_scale=0.0 if args.fast else (3.0 if args.live else 1.0))
    label = "MOCK (deterministic, no API calls)" if info["is_mock"] else f"REAL model {info['provider']}:{info['model']}"
    print(f"TraceLens demo · {label} · sending traces to {args.endpoint}\n")

    questions = [("custom", args.question)] if args.question else (
        list(SCENARIOS.items()) if args.scenario == "all" else [(args.scenario, SCENARIOS[args.scenario])])
    failures = 0
    for scenario, question in questions:
        try:
            trace_id, answer = run_question(graph, question, scenario)
        except Exception as exc:  # noqa: BLE001 - the failure is recorded in the trace
            failures += 1
            trace_id = str(graph.last_trace.id) if graph.last_trace else "?"
            print(f"[{scenario}] {question}\n  !! FAILED: {type(exc).__name__}: {exc}"
                  f"\n  inspect the failed run: {args.ui_url}/trace/{trace_id}\n")
            if args.traceback:
                import traceback

                traceback.print_exc()
            continue
        print(f"[{scenario}] {question}\n  -> {answer}\n  trace: {args.ui_url}/trace/{trace_id}\n")

    ok = client.flush(15)
    failed = client.exporter.failed_payloads
    if not ok or failed:
        print(f"WARNING: {failed} trace payload(s) could not be delivered to {args.endpoint}. Is the backend running?")
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
