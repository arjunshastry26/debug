# TraceLens

**An interactive debugger for LLM application execution traces.**

When an agent gives a wrong answer, TraceLens shows *which step* introduced the error:
the exact prompt that was built, what the model was given and returned, which tool it
selected and with which arguments, what the tool returned, which documents retrieval
produced and whether they ever reached the model.

It combines GDB-style step inspection, distributed tracing, an interactive execution
graph and an LLM prompt/output inspector, and nothing else. It is not a general
observability, analytics, cost-tracking or evaluation platform.

> TraceLens records **observable** execution: prompts, structured decisions, model
> outputs, tool calls, retrieval evidence and events. It does not and cannot reveal a
> model's hidden chain-of-thought.

```
┌────────────────┐  spans (batch or live)   ┌───────────────────┐        ┌────────────┐
│ your LLM app   │ ───────────────────────▶ │ FastAPI backend   │ ─────▶ │ PostgreSQL │
│ + tracelens SDK│   POST /api/v1/traces    │ ingest · graph ·  │        └────────────┘
│ (LangChain /   │                          │ diagnostics · RAG │
│  LangGraph /   │                          │ · SSE stream      │
│  OpenTelemetry)│                          └─────────┬─────────┘
└────────────────┘                                    │ REST + Server-Sent Events
                                                      ▼
                                   ┌──────────────────────────────────────────┐
                                   │ React UI: explorer · execution graph ·   │
                                   │ span tree · timeline/stepper · inspector │
                                   │ · RAG inspector · integration guide      │
                                   └──────────────────────────────────────────┘
```

## Quick start (Docker)

```bash
cp .env.example .env
docker compose up --build -d                    # postgres + API (:8000) + UI (:3000)
docker compose --profile demo run --rm demo     # generate demo traces (mock model, no API key)
```

Open http://localhost:3000.

## Local development

Requirements: Python 3.11+ for the backend (3.10+ for the SDK and demo), Node 20+, PostgreSQL 14+.

```bash
# API
pip install -r backend/requirements.txt
export TRACELENS_DATABASE_URL=postgresql+psycopg://tracelens:tracelens@localhost:5432/tracelens
cd backend && uvicorn app.main:app --reload --port 8000      # tables are created on startup

# UI (proxies /api to :8000)
cd frontend && npm install && npm run dev                     # http://localhost:5173

# Demo traces
pip install -r demo/requirements.txt -e ./sdk
python demo/agent.py --scenario all                           # deterministic mock model
python demo/agent.py --scenario password --live               # watch it stream into the debugger
```

## Instrumenting an application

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
        result = execute_tool(response)
        span.record_tool("lookup_order", arguments={"order_id": "1042"}, result=result)
```

The SDK generates trace/span ids, tracks parent/child relationships through the
OpenTelemetry context (works across `asyncio` tasks and copied thread contexts),
measures durations, records exceptions (with origin tracking as they propagate), and
exports from a background thread that never raises into your app.

| Integration | How |
|---|---|
| LangChain | `TraceLensCallbackHandler(client)` in `config={"callbacks": [...]}`: chat models, tools, retrievers, chains |
| LangGraph | `instrument_graph(graph, client, node_types={...})`: one trace per run; nodes, router decisions, model/tool calls; manual spans inside nodes nest correctly |
| OpenTelemetry | `TraceLensSpanExporter` for the OTel SDK; maps GenAI semantic-convention attributes |
| Decorators | `@tracelens.observe()` / `@client.observe()` (sync and async) |
| Cross-service | `tracelens.inject(headers, ...)` / `client.trace(..., headers=request.headers)` (W3C traceparent) |
| Live streaming | `TraceLens(mode="live")` sends spans at start and end |
| Any language | `POST /api/v1/traces` (upsert by id) |

Full documentation is in the in-app **Guide** page (`frontend/src/pages/IntegrationGuidePage.tsx`).

## What the debugger provides

* **Trace Explorer**: search and filter traces by status, application, contained span type, mock/real execution and failures; paginated, auto-refreshing.
* **Execution graph** (React Flow + dagre), generated from stored spans only:
  sequence edges between consecutive operations (concurrent siblings branch), dashed
  parent→child edges, node status (success / error / interrupted / running pulse),
  type, duration, step number and issue count. Click to inspect; parent and children
  are highlighted; nested operations expand and collapse; zoom, pan and minimap.
* **Span tree**: hierarchical parent/child view.
* **Timeline and stepper**: chronological Gantt; previous/next/first/last (`←`/`→`,
  `j`/`k`, `u` = go to parent); *step mode* dims operations that hadn't started at
  the selected step; *"which step produced…"* finds the operation whose output
  contains a given text. Navigation reads stored records and never re-runs a model.
* **Span inspector** tabs: Input, Output, LLM (model config, system prompt, user
  prompt, context, tool calls, response, structured output, raw response, provider
  metadata, token usage), Tool (arguments, result, requesting LLM span), Retrieval,
  Metadata, Events, Errors (exception, stack trace, diagnostics), Compare (previous
  output vs. current input, data flow between spans), State (completed/running
  operations and the latest graph-state snapshot at that step). JSON is syntax
  highlighted and collapsible, with copy-to-clipboard everywhere.
* **RAG Inspector**: user query → query embedding → vector retrieval → chunks →
  context construction → LLM → response, built from the recorded spans; ranked
  chunks with similarity bars, threshold markers and whether each chunk reached the
  model (recorded via `mark_documents_used`, else inferred from the LLM inputs);
  flags empty, missing and low-scoring results and query rewriting.
* **Deterministic diagnostics**: failed LLM calls (with provider-error
  classification), tool exceptions (linked to the LLM call that produced the
  arguments), missing/unknown tool arguments, malformed or schema-violating structured
  output, empty model responses, failed/empty/low-score retrieval, retrieved context
  that never reached the model, interrupted or never-finished spans, invalid
  parent/child links (missing parents, timing inconsistencies, cycles) and failed
  validation steps. Every issue includes the affected span, the recorded evidence and
  a fixed, rule-specific debugging direction.
* **Live streaming**: running traces stream over SSE; new spans appear, running ones
  pulse, failures turn red. Historical inspection doesn't depend on it.

## Demo application

`demo/` holds a LangGraph support agent (`receive_input → agent → [tools → agent]* → finalize`)
with three tools: order lookup, calculator, and help-center search (deterministic
embedding + vector search). The `mock` provider is a rule-based chat model, so the demo
works offline and gives the same trace every time. Mock runs are tagged
`execution_mode=mock` and each mock LLM span is labelled. `--provider openai`,
`--provider groq` or `--provider local` (any OpenAI-compatible server) runs a real model; this needs
`langchain-openai`.

| scenario | what it demonstrates |
|---|---|
| `order` | tool selection and execution, final answer |
| `password` | RAG: embedding, retrieval with scores, chunks passed to the model |
| `calculator` | structured tool arguments |
| `tool_error` | tool exception, agent recovery |
| `low_retrieval` | all scores below threshold, no context reaches the model |
| `missing_args` | model omits a required tool argument; validation step fails |
| `empty_response` | model returns an empty completion |

## API

| Method | Path | |
|---|---|---|
| POST | `/api/v1/traces` | ingest/upsert a trace and spans (batch or incremental) |
| GET | `/api/v1/traces` | list: `q`, `status`, `application`, `span_type`, `has_errors`, `execution_mode`, `tag`, `start_after`, `start_before`, `limit`, `offset` |
| GET | `/api/v1/traces/{id}` | trace detail |
| GET | `/api/v1/traces/{id}/spans` | spans (with events and retrieved documents); `span_type`, `status`, `limit`, `offset` |
| GET | `/api/v1/spans/{id}` | span detail with children and previous/next span |
| GET | `/api/v1/traces/{id}/events` | chronological event log |
| GET | `/api/v1/traces/{id}/stream` | Server-Sent Events: `snapshot`, then `update` per ingestion |
| GET | `/api/v1/traces/{id}/graph` | execution graph (nodes, edges, execution order) |
| GET | `/api/v1/traces/{id}/diagnostics` | detected issues with evidence |
| GET | `/api/v1/traces/{id}/rag` | RAG inspection view |
| GET | `/api/v1/applications`, `/api/v1/health`, `/api/v1/meta` | |

Interactive OpenAPI docs: http://localhost:8000/docs.

## Data model

`applications`, `traces`, `spans`, `span_events` and `retrieval_documents` use UUID keys,
foreign keys with cascading deletes, JSONB for inputs, outputs, metadata and LLM/tool/retrieval
details, and indexes for trace listing and ordered span retrieval. `spans.parent_span_id`
is indexed but deliberately has no self-referencing foreign key: spans can arrive out of
order during live streaming, and broken relationships must be stored so they can be reported.
The schema is created on startup (`Base.metadata.create_all`).

## Tests

```bash
cd backend && python -m pytest                       # SQLite in-memory
TRACELENS_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/tracelens_test \
  python -m pytest                                   # PostgreSQL
cd frontend && npx tsc -b && npx vitest run
```

The backend suite (67 tests) and frontend suite (9 tests) covers trace and span creation, nesting and parent/child
links, durations, exception handling, ingestion and retrieval, filtering and pagination,
validation errors, graph generation (sequence, concurrency, orphans, cycles), every
diagnostic rule, RAG capture and analysis, the OpenTelemetry bridge, the LangChain and
LangGraph adapters, live SSE updates against a real server, and integration tests that
run the demo agent and read its execution graph, RAG view and diagnostics back from the API.

## Project structure

```
backend/app/   api/ (routes) · core/ (settings) · database/ · models/ · schemas/
               services/ (ingestion, queries, graph, diagnostics, rag, live) · instrumentation/ (span taxonomy)
backend/tests/
frontend/src/  pages/ · features/{traces,debugger,rag}/ · components/ · hooks/ · services/ · types/ · lib/
sdk/tracelens/ client · span · context (OTel) · exporter · propagation · otel · integrations/{langchain,langgraph}
demo/          agent.py · tools.py · providers.py
```
