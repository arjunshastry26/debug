"""Model providers for the demo agent.

* ``mock``   – deterministic rule-based chat model (no network, no API key)
* ``openai`` – any OpenAI-compatible API via ``langchain-openai`` (OPENAI_API_KEY)
* ``groq``   – Groq's OpenAI-compatible API (GROQ_API_KEY)
* ``local``  – an OpenAI-compatible local server (Ollama, vLLM, LM Studio, llama.cpp)

Mock executions are always labelled as such in the trace (``execution_mode=mock`` on the
trace and ``is_mock`` on every LLM span).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

MOCK_MODEL_NAME = "nimbus-mock-agent-v1"


class MockChatModel(BaseChatModel):
    """Deterministic stand-in for a tool-calling chat model.

    Decisions are keyword rules on the latest user message, so every run of a scenario
    produces the same tool calls and answers. Latency is simulated (deterministically)
    so timelines look realistic; set ``latency_scale=0`` to disable.
    """

    latency_scale: float = 1.0

    @property
    def _llm_type(self) -> str:
        return "mock-chat"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model_name": MOCK_MODEL_NAME}

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN201
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kwargs)

    def _get_ls_params(self, stop=None, **kwargs: Any):  # noqa: ANN001, ANN202
        params = super()._get_ls_params(stop=stop, **kwargs)
        params["ls_provider"] = "mock"
        params["ls_model_name"] = MOCK_MODEL_NAME
        return params

    def _sleep(self, key: str) -> None:
        if self.latency_scale > 0:
            jitter = int(hashlib.md5(key.encode()).hexdigest()[:4], 16) / 0xFFFF
            time.sleep((0.12 + 0.25 * jitter) * self.latency_scale)

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:  # noqa: ANN001
        human = next((m for m in reversed(messages) if m.type == "human"), None)
        question = str(human.content) if human else ""
        tool_results = [m for m in messages if m.type == "tool"]
        self._sleep(question + str(len(tool_results)))
        message = self._answer(question, tool_results[-1]) if tool_results else self._decide(question)
        prompt_tokens = sum(len(str(m.content).split()) for m in messages)
        out_tokens = len(str(message.content).split()) + 12 * len(message.tool_calls)
        message.usage_metadata = {"input_tokens": prompt_tokens, "output_tokens": out_tokens,
                                  "total_tokens": prompt_tokens + out_tokens}
        message.response_metadata = {"model_name": MOCK_MODEL_NAME, "finish_reason":
                                     "tool_calls" if message.tool_calls else "stop", "mock": True}
        return ChatResult(generations=[ChatGeneration(message=message)])

    # -- rules -------------------------------------------------------------------
    @staticmethod
    def _call(name: str, args: dict) -> AIMessage:
        call_id = "call_" + hashlib.md5(f"{name}{json.dumps(args, sort_keys=True)}".encode()).hexdigest()[:10]
        return AIMessage(content="", tool_calls=[{"id": call_id, "name": name, "args": args}])

    def _decide(self, question: str) -> AIMessage:
        q = question.lower()
        if "klingon" in q:
            return AIMessage(content="")  # empty completion (exercises the diagnostics)
        order = re.search(r"\border\s*#?\s*(\d{3,6})", q)
        if "order" in q:
            return self._call("get_order_status", {"order_id": order.group(1)} if order else {})
        if "%" in q or any(op in q for op in (" plus ", " times ", " minus ", "*", "+")):
            pct = re.search(r"([\d.]+)\s*%\s*of\s*([\d.]+)", q)
            expression = f"{float(pct.group(1)) / 100} * {pct.group(2)}" if pct else re.sub(r"[^\d.+\-*/() ]", "", q).strip()
            return self._call("calculator", {"expression": expression})
        keywords = " ".join(w for w in re.findall(r"[a-z0-9]+", q) if len(w) > 3)
        return self._call("search_knowledge_base", {"query": keywords or question})

    @staticmethod
    def _answer(question: str, tool_message: BaseMessage) -> AIMessage:
        content = str(tool_message.content)
        if getattr(tool_message, "status", None) == "error" or content.startswith("Error"):
            if "order_id" in content and "Field required" in content:
                return AIMessage(content="I need your order number to check its status. Could you share it?")
            return AIMessage(content="Sorry — I couldn't complete that lookup: "
                             + content.split("\n")[0].removeprefix("Error: ") + ". Please double-check the details.")
        name = getattr(tool_message, "name", "")
        if name == "get_order_status":
            data = json.loads(content.replace("'", '"').replace("None", "null"))
            eta = f", expected delivery {data['eta']}" if data.get("eta") else ""
            via = f" via {data['carrier']}" if data.get("carrier") else ""
            return AIMessage(content=f"Order {data['order_id']} is {data['status']}{via}{eta}.")
        if name == "calculator":
            return AIMessage(content=f"The result is {content}.")
        if content == "NO_RELEVANT_DOCUMENTS":
            return AIMessage(content="I couldn't find anything about that in the help center. "
                             "I'll pass your question to a human agent.")
        first = content.split("\n\n")[0]
        source = first[1:first.index("]")] if first.startswith("[") else "help center"
        answer = first.split(": ", 1)[1] if ": " in first else first
        return AIMessage(content=f"{answer} (source: {source})")


# Tool-calling models, best first. Groq's catalogue changes over time, so the demo asks
# the API which models this key can use and takes the first preferred one available.
GROQ_PREFERRED_MODELS = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "qwen/qwen3-32b",
    "moonshotai/kimi-k2-instruct",
    "llama-3.1-8b-instant",
]
_NON_CHAT = ("whisper", "tts", "guard", "playai", "embed", "distil", "orpheus", "compound")


def pick_available_model(base_url: str, api_key: str, preferred: list[str]) -> str:
    """Return the first preferred model the API lists, else any chat-capable model."""
    import httpx

    try:
        response = httpx.get(f"{base_url.rstrip('/')}/models",
                             headers={"Authorization": f"Bearer {api_key}"}, timeout=15)
        response.raise_for_status()
        available = [m["id"] for m in response.json().get("data", []) if m.get("active", True)]
    except Exception as exc:  # noqa: BLE001
        print(f"(could not list models at {base_url}: {exc}; trying {preferred[0]})")
        return preferred[0]
    for name in preferred:
        if name in available:
            return name
    chat = [m for m in available if not any(word in m.lower() for word in _NON_CHAT)]
    if not chat:
        raise SystemExit(f"No chat models available for this key at {base_url}. Listed: {available}")
    return sorted(chat)[0]


def get_chat_model(provider: str = "mock", model: str | None = None, base_url: str | None = None,
                   latency_scale: float = 1.0) -> tuple[BaseChatModel, dict[str, Any]]:
    """Return (chat model, description) for the requested provider."""
    if provider == "mock":
        return MockChatModel(latency_scale=latency_scale), {"provider": "mock", "model": MOCK_MODEL_NAME, "is_mock": True}
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SystemExit("Install langchain-openai for real model execution: pip install langchain-openai") from exc
    if provider == "openai":
        if not os.getenv("OPENAI_API_KEY"):
            raise SystemExit("OPENAI_API_KEY is not set (use --provider mock for the offline demo)")
        name = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        return ChatOpenAI(model=name, temperature=0, base_url=base_url or os.getenv("OPENAI_BASE_URL")), {
            "provider": "openai", "model": name, "is_mock": False}
    if provider == "groq":
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise SystemExit("GROQ_API_KEY is not set (create one at https://console.groq.com/keys)")
        url = base_url or "https://api.groq.com/openai/v1"
        name = model or os.getenv("GROQ_MODEL") or pick_available_model(url, key, GROQ_PREFERRED_MODELS)
        return ChatOpenAI(model=name, temperature=0, base_url=url, api_key=key), {
            "provider": "groq", "model": name, "base_url": url, "is_mock": False}
    if provider == "local":
        url = base_url or os.getenv("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
        name = model or os.getenv("LOCAL_LLM_MODEL", "llama3.1")
        return ChatOpenAI(model=name, temperature=0, base_url=url, api_key=os.getenv("LOCAL_LLM_API_KEY", "local")), {
            "provider": "local", "model": name, "base_url": url, "is_mock": False}
    raise SystemExit(f"unknown provider {provider!r}; use mock, openai, groq or local")
