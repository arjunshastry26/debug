<div align="center">

# 🔍 TraceLens

**An interactive debugger for LLM and agent execution traces.**

Find the exact step where your agent went wrong: the prompt it built, what the model saw and
returned, which tool it picked and with what arguments, and which retrieved documents actually
reached the model.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)

<img src="tracelens/docs/images/debugger-tool-error.png" alt="TraceLens debugger: execution graph, timeline, failed tool span and diagnostics" width="100%">

</div>

---

## Why

When an agent gives a wrong answer, logs rarely tell you *which* step caused it. TraceLens
records every observable operation of a request as a tree of spans (prompt construction,
model calls, structured decisions, tool calls, retrieval, intermediate results) and lets you
step through them like a debugger.

> TraceLens shows **recorded, observable** execution. It does not claim to reveal a model's
> hidden reasoning.

It is deliberately *only* a trace debugger: no billing, cost dashboards, dataset management or
general APM.

## Features

| | |
|---|---|
| **Execution graph** | Interactive React Flow graph built from stored spans: execution order, parent/child nesting, concurrent branches, status, duration. Expand/collapse, zoom, minimap. |
| **Step debugger** | Chronological timeline with prev/next (`←` `→`), step mode, and the workflow state at any step. Nothing is re-run. |
| **Span inspector** | Input, output, system/user prompt, model context, tool calls, raw response, token usage, errors and stack traces, with copy to clipboard. |
| **Data flow** | "Which step produced this text?" search, plus which later steps reused an output. |
| **RAG inspector** | Query → embedding → retrieval → chunks → context → LLM → answer, with similarity scores and whether each chunk reached the model. |
| **Diagnostics** | Rule-based detection of failed LLM calls, tool exceptions, missing/invalid tool arguments, schema-violating outputs, empty responses, low-score or empty retrieval, dropped context, interrupted spans and broken parent links. Every issue cites its evidence. |
| **Live streaming** | Watch a run as it executes over Server-Sent Events. |
| **Integrations** | Python SDK, LangChain callbacks, LangGraph adapter, OpenTelemetry exporter, W3C trace propagation, plain HTTP API. |

<table>
<tr>
<td width="50%"><img src="tracelens/docs/images/debugger-llm-inspector.png" alt="LLM inspector"><br><sub><b>LLM inspector:</b> system prompt, user prompt and the exact context the model received.</sub></td>
<td width="50%"><img src="tracelens/docs/images/rag-inspector.png" alt="RAG inspector"><br><sub><b>RAG inspector:</b> ranked chunks, scores against the threshold, and what reached the model.</sub></td>
</tr>
</table>

<img src="tracelens/docs/images/trace-explorer.png" alt="Trace explorer" width="100%">

## Quick start

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
git clone https://github.com/arjunshastry26/debug.git
cd debug/tracelens
cp .env.example .env                              # PowerShell: Copy-Item .env.example .env
docker compose up --build -d                      # PostgreSQL + API (:8000) + UI (:3000)
docker compose --profile demo run --rm demo       # seed demo traces (no API key needed)
```

Open **http://localhost:3000**. API docs are at http://localhost:8000/docs.

> **Windows PowerShell 5.1** doesn't support `&&`; run the commands one per line.

### Try it with a real model

The demo agent runs on a deterministic mock model by default. It can also use real models:

```bash
# Groq (free API key: https://console.groq.com/keys); picks an available tool-calling model
GROQ_API_KEY=gsk_... docker compose --profile demo run --rm demo --provider groq

# OpenAI
OPENAI_API_KEY=sk-... docker compose --profile demo run --rm demo --provider openai

# Any OpenAI-compatible local server (Ollama, vLLM, LM Studio)
python demo/agent.py --provider local --model llama3.2 --base-url http://localhost:11434/v1
```

In PowerShell, set keys with `$env:GROQ_API_KEY = "..."` first. Mock and real runs are labelled
separately in the UI.

## Instrument your own app

All commands below run from the `tracelens/` folder.

```bash
pip install -e ./sdk          # or "./sdk[langgraph]" / "./sdk[otel]"
```

```python
from tracelens import TraceLens

client = TraceLens(endpoint="http://localhost:8000", application="support-bot")

with client.trace("customer_query", input=question) as trace:
    with trace.span("prompt_construction") as span:
        prompt = build_prompt(question)
        span.set_output(prompt)

    with trace.span("llm_invocation") as span:
        response = llm.invoke(prompt)
        span.record_llm(model="gpt-4o-mini", provider="openai", user_prompt=prompt,
                        response_text=response.content, tool_calls=response.tool_calls)

    with trace.span("tool_execution") as span:
        result = lookup_order("1042")
        span.record_tool("lookup_order", arguments={"order_id": "1042"}, result=result)
```

IDs, parent/child links, timing, exceptions and delivery are automatic. Export happens on a
background thread and never raises into your app.

<details>
<summary><b>LangChain, LangGraph, OpenTelemetry, decorators, retrieval</b></summary>

```python
# LangChain: chat models, tools and retrievers become spans
from tracelens.integrations.langchain import TraceLensCallbackHandler
chain.invoke(inputs, config={"callbacks": [TraceLensCallbackHandler(client)]})

# LangGraph: one trace per run, one span per node
from tracelens.integrations.langgraph import instrument_graph
graph = instrument_graph(builder.compile(), client, name="support_agent",
                         node_types={"agent": "agent_decision", "tools": "tool_execution"})
graph.invoke({"messages": [("user", "Where is order 1042?")]})

# Decorators (sync and async)
import tracelens
@tracelens.observe(span_type="tool_execution")
def search_web(query: str) -> list[str]: ...

# Retrieval with scores, plus which documents reached the model
with trace.span("retrieval") as span:
    span.record_retrieval(query=q, documents=[{"document_id": d.id, "content": d.text,
                                               "score": d.score} for d in hits])
    span.mark_documents_used(d.id for d in context_docs)

# OpenTelemetry: send existing OTel spans (GenAI semantic conventions) to TraceLens
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from tracelens.otel import TraceLensSpanExporter
provider.add_span_processor(BatchSpanProcessor(TraceLensSpanExporter(endpoint="http://localhost:8000")))

# Live mode: stream spans as they start and finish
client = TraceLens(endpoint="http://localhost:8000", mode="live")
```

The full guide is built into the UI (**Guide** in the sidebar).
</details>

## Architecture

```
 your LLM app ──► tracelens SDK ──► POST /api/v1/traces ──► FastAPI ──► PostgreSQL
 (LangChain /      (batch or live)                          │  ingest · graph ·
  LangGraph /                                               │  diagnostics · RAG
  OpenTelemetry)                                            ▼
                                         React UI ◄── REST + Server-Sent Events
```

| Component | Stack |
|---|---|
| `backend/` | Python 3.11+, FastAPI, Pydantic, SQLAlchemy 2, PostgreSQL (JSONB) |
| `sdk/` | Python 3.10+, OpenTelemetry context propagation, httpx |
| `frontend/` | React 19, TypeScript, Vite, Tailwind CSS 4, React Flow, TanStack Query |
| `demo/` | LangGraph agent with mock, Groq, OpenAI and local model providers |

<details>
<summary><b>API reference</b></summary>

| Method | Path | |
|---|---|---|
| `POST` | `/api/v1/traces` | Ingest or update a trace and its spans (idempotent per id) |
| `GET` | `/api/v1/traces` | List traces; filter by `q`, `status`, `application`, `span_type`, `has_errors`, `execution_mode`, `tag`, time range; paginate with `limit`/`offset` |
| `GET` | `/api/v1/traces/{id}` | Trace detail |
| `GET` | `/api/v1/traces/{id}/spans` | Spans with events and retrieved documents |
| `GET` | `/api/v1/spans/{id}` | Span detail with children and previous/next span |
| `GET` | `/api/v1/traces/{id}/events` | Chronological event log |
| `GET` | `/api/v1/traces/{id}/stream` | Live updates (Server-Sent Events) |
| `GET` | `/api/v1/traces/{id}/graph` | Execution graph |
| `GET` | `/api/v1/traces/{id}/diagnostics` | Detected issues with evidence |
| `GET` | `/api/v1/traces/{id}/rag` | RAG inspection view |
| `DELETE` | `/api/v1/traces/{id}` | Delete a trace |
</details>

<details>
<summary><b>Project structure</b> (inside <code>tracelens/</code>)</summary>

```
backend/app/
  api/              HTTP routes
  core/             settings
  database/         engine, portable column types
  models/           applications, traces, spans, span_events, retrieval_documents
  schemas/          ingestion + response models
  services/         ingestion, queries, graph, diagnostics, rag, live (SSE broker)
  instrumentation/  span taxonomy
backend/tests/      API, SDK, integrations, live streaming, demo integration tests
frontend/src/
  pages/            Trace Explorer, Trace Debugger, RAG Inspector, Integration Guide
  features/         traces/ debugger/ rag/
  components/ hooks/ services/ types/ lib/
sdk/tracelens/      client, span, context, exporter, propagation, otel, integrations/
demo/               agent.py, tools.py, providers.py
```
</details>

## Development

From the `tracelens/` folder:

```bash
pip install -r backend/requirements.txt -r backend/requirements-dev.txt -e "./sdk[langgraph,otel]"
cd backend && uvicorn app.main:app --reload       # needs TRACELENS_DATABASE_URL (or sqlite:///./tracelens.db)
cd frontend && npm install && npm run dev         # http://localhost:5173
```

Tests:

```bash
cd backend && python -m pytest                    # 67 tests; set TRACELENS_TEST_DATABASE_URL for PostgreSQL
cd frontend && npx tsc -b && npx vitest run       # typecheck + 9 tests
```

More detail: [tracelens/README.md](tracelens/README.md) and the in-app **Guide**.

## Limitations

TraceLens is built for local and team debugging and isn't hardened as a multi-tenant service yet:
no authentication, no schema migrations (tables are created on startup), no trace retention
policy, and live streaming assumes a single API process.

## License

[MIT](LICENSE)
