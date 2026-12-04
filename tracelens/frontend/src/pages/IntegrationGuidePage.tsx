import type { ReactNode } from "react";
import { CopyButton } from "@/components/CopyButton";
import { SPAN_TYPE_META, SPAN_TYPES } from "@/lib/spanMeta";

function Code({ children, lang = "python" }: { children: string; lang?: string }) {
  return (
    <div className="relative my-2 rounded border border-line bg-[#0d1118]">
      <div className="flex items-center border-b border-line/60 px-2.5 py-1 text-[10px] uppercase tracking-wider text-faint">
        {lang}
        <span className="ml-auto">
          <CopyButton value={children.trim()} />
        </span>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-[12px] leading-[1.6] text-fg">{children.trim()}</pre>
    </div>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4 border-b border-line/60 pb-6 pt-5">
      <h2 className="mb-2 text-[15px] font-semibold">{title}</h2>
      <div className="space-y-2 text-[13px] leading-relaxed text-fg/90">{children}</div>
    </section>
  );
}

const TOC = [
  ["install", "Install"],
  ["quickstart", "Quick start"],
  ["types", "Span types"],
  ["llm", "Recording LLM calls"],
  ["tools", "Tool calls"],
  ["retrieval", "Retrieval (RAG)"],
  ["nesting", "Nesting, decorators, async"],
  ["errors", "Exceptions & failures"],
  ["live", "Live streaming"],
  ["langchain", "LangChain"],
  ["langgraph", "LangGraph"],
  ["otel", "OpenTelemetry"],
  ["propagation", "Cross-service propagation"],
  ["api", "HTTP ingestion API"],
  ["demo", "Demo agent"],
];

export function IntegrationGuidePage() {
  return (
    <div className="flex h-full">
      <nav className="w-[220px] shrink-0 overflow-y-auto border-r border-line bg-panel px-3 py-4">
        <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">Integration guide</div>
        {TOC.map(([id, label]) => (
          <a key={id} href={`#${id}`} className="block rounded px-2 py-1 text-[12.5px] text-muted hover:bg-panel-2 hover:text-fg">
            {label}
          </a>
        ))}
      </nav>
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[860px] px-8 py-4">
          <h1 className="pt-3 text-[20px] font-semibold">Instrumenting Python applications</h1>
          <p className="mt-1 text-[13px] text-muted">
            TraceLens records the observable execution of an LLM application — prompts, model calls, structured
            outputs, tool calls, retrievals and errors — as a trace of nested spans. It does not and cannot reveal a
            model's hidden reasoning; it shows exactly what went into and came out of each step.
          </p>

          <Section id="install" title="Install">
            <p>The SDK lives in <code className="font-mono">sdk/</code> of this repository.</p>
            <Code lang="bash">{`pip install -e ./sdk            # core (httpx, opentelemetry-api)
pip install -e "./sdk[langgraph]"  # + LangChain / LangGraph adapters
pip install -e "./sdk[otel]"       # + OpenTelemetry SDK exporter bridge`}</Code>
            <p>Configuration can come from arguments or environment variables:</p>
            <Code lang="bash">{`TRACELENS_ENDPOINT=http://localhost:8000   # API base URL
TRACELENS_APPLICATION=support-bot           # groups traces in the explorer
TRACELENS_MODE=live                         # batch (default) | live
TRACELENS_ENABLED=false                     # turn exporting off`}</Code>
          </Section>

          <Section id="quickstart" title="Quick start">
            <Code>{`from tracelens import TraceLens

client = TraceLens(endpoint="http://localhost:8000", application="support-bot")

with client.trace("customer_query", input=question) as trace:
    with trace.span("prompt_construction") as span:
        prompt = build_prompt(question)
        span.set_output(prompt)

    with trace.span("llm_invocation") as span:
        response = llm.invoke(prompt)
        span.record_llm(model="gpt-4o-mini", provider="openai",
                        user_prompt=prompt, response_text=response.content)

    with trace.span("tool_execution") as span:
        result = execute_tool(response)
        span.record_tool("lookup_order", arguments={"order_id": "1042"}, result=result)

    trace.set_output(result)`}</Code>
            <p>
              Trace and span ids, parent/child links, timing, exceptions and delivery are handled automatically. A span
              named after a span type (like <code className="font-mono">"llm_invocation"</code>) gets that type; pass{" "}
              <code className="font-mono">trace.span("chat", "llm_invocation")</code> to set it explicitly. Exports run on
              a background thread and never raise into your application; call{" "}
              <code className="font-mono">client.flush()</code> before a short script exits.
            </p>
          </Section>

          <Section id="types" title="Span types">
            <div className="grid grid-cols-2 gap-1.5">
              {SPAN_TYPES.map((t) => (
                <div key={t} className="flex items-center gap-2 rounded border border-line bg-panel-2 px-2 py-1">
                  <span className="w-8 font-mono text-[10px] font-semibold" style={{ color: SPAN_TYPE_META[t].color }}>
                    {SPAN_TYPE_META[t].short}
                  </span>
                  <code className="font-mono text-[12px]">{t}</code>
                  <span className="ml-auto text-[11px] text-muted">{SPAN_TYPE_META[t].label}</span>
                </div>
              ))}
            </div>
            <p>Every span records: id, trace id, parent id, name, type, start/end time, duration, status (running, success, error, interrupted), input, output, metadata, events and error details.</p>
          </Section>

          <Section id="llm" title="Recording LLM calls">
            <Code>{`with trace.span("llm_invocation") as span:
    span.record_llm(
        model="gpt-4o-mini", provider="openai",
        system_prompt=system, user_prompt=question,
        context=retrieved_passages,             # what the model was given
        parameters={"temperature": 0.2},
        available_tools=tool_schemas,           # enables missing-argument checks
    )
    response = client_llm.chat(...)
    span.record_llm(
        response_text=response.text,
        tool_calls=response.tool_calls,         # OpenAI or LangChain format
        raw_response=response.raw,
        token_usage={"input_tokens": 812, "output_tokens": 64},
        response_metadata={"finish_reason": "stop"},
        output_schema=decision_schema,          # validates structured output
    )`}</Code>
            <p>
              Tool calls in OpenAI wire format keep the raw argument string so malformed JSON is detected. Pass{" "}
              <code className="font-mono">is_mock=True</code> for simulated models so the UI marks them clearly.
            </p>
          </Section>

          <Section id="tools" title="Tool calls">
            <Code>{`with trace.span("tool_execution") as span:
    span.record_tool("get_order_status", arguments=args,
                     args_schema={"required": ["order_id"]},
                     tool_call_id=call["id"])           # links back to the LLM's tool call
    result = get_order_status(**args)                 # exceptions are recorded and re-raised
    span.record_tool("get_order_status", result=result)`}</Code>
          </Section>

          <Section id="retrieval" title="Retrieval (RAG)">
            <Code>{`with trace.span("retrieval") as span:
    with span.span("embedding") as emb:                 # optional nested embedding step
        vector = embed(search_query)
    hits = store.search(vector, k=4)
    span.record_retrieval(
        query=user_question, search_query=search_query,
        documents=[{"document_id": h.id, "content": h.text, "score": h.score,
                    "metadata": h.meta} for h in hits],   # or LangChain Documents
        top_k=4, score_threshold=0.5, embedding_model="text-embedding-3-small",
    )
    context = [h for h in hits if h.score >= 0.5]
    span.mark_documents_used(h.id for h in context)    # what actually reached the model`}</Code>
            <p>
              If you don't call <code className="font-mono">mark_documents_used</code>, the RAG inspector infers usage by
              matching document text against the inputs of the following LLM call, and labels it "inferred".
            </p>
          </Section>

          <Section id="nesting" title="Nesting, decorators and async">
            <Code>{`import tracelens

@tracelens.observe(span_type="tool_execution")      # records args and return value
def search_web(query: str) -> list[str]: ...

def build_prompt(q):
    with tracelens.span("prompt_construction") as s:  # attaches to the current span
        ...                                           # no-op when no trace is active

@client.observe()                                     # starts a trace if none is active
async def handle(question): ...`}</Code>
            <p>
              The current trace/span live in the OpenTelemetry context (contextvars), so nesting follows{" "}
              <code className="font-mono">asyncio</code> tasks and threads started with{" "}
              <code className="font-mono">contextvars.copy_context()</code>.
            </p>
          </Section>

          <Section id="errors" title="Exceptions and failures">
            <p>
              An exception leaving a span marks it <code className="font-mono">error</code> with type, message and stack
              trace; parents it propagates through point back to the originating span.{" "}
              <code className="font-mono">KeyboardInterrupt</code> / cancellation mark spans{" "}
              <code className="font-mono">interrupted</code>, as do spans still open when the trace ends. For handled
              failures use <code className="font-mono">span.record_exception(exc)</code> or{" "}
              <code className="font-mono">span.set_error("message", type="ValidationError")</code>.
            </p>
            <p>
              The debugger's <b>Issues</b> panel runs deterministic checks on the stored data: failed LLM calls, tool
              exceptions, missing/unknown tool arguments, malformed or schema-violating structured output, empty
              responses, failed/empty/low-score retrieval, retrieved context that never reached the model, interrupted
              spans and inconsistent parent/child links. Each issue shows the recorded evidence it is based on.
            </p>
          </Section>

          <Section id="live" title="Live streaming">
            <Code>{`client = TraceLens(endpoint="http://localhost:8000", mode="live")`}</Code>
            <p>
              In live mode every span is sent when it starts and again when it finishes. Open the trace in the debugger
              while it runs: new spans appear, running spans pulse and failures turn red as Server-Sent Events arrive
              from <code className="font-mono">GET /api/v1/traces/{"{id}"}/stream</code>. Historical traces never need
              streaming.
            </p>
          </Section>

          <Section id="langchain" title="LangChain">
            <Code>{`from tracelens.integrations.langchain import TraceLensCallbackHandler

handler = TraceLensCallbackHandler(client)
chain.invoke(inputs, config={"callbacks": [handler]})`}</Code>
            <p>
              Chat models/LLMs become <code className="font-mono">llm_invocation</code> spans (messages, system/user prompt,
              parameters, offered tools, tool calls, raw response, token usage), tools become{" "}
              <code className="font-mono">tool_execution</code> spans and retrievers become{" "}
              <code className="font-mono">retrieval</code> spans with documents and scores. Inside an active{" "}
              <code className="font-mono">client.trace(...)</code> runs join that trace; otherwise each top-level run starts
              one. Pass <code className="font-mono">metadata={"{"}"tracelens_context": ...{"}"}</code> in the run config to
              record the exact context you gave the model.
            </p>
          </Section>

          <Section id="langgraph" title="LangGraph">
            <Code>{`from tracelens.integrations.langgraph import instrument_graph

graph = instrument_graph(
    builder.compile(), client, name="support_agent",
    node_types={"agent": "agent_decision", "tools": "tool_execution",
                "route": "tool_selection"},
)
result = graph.invoke({"messages": [("user", "Where is order 1042?")]})
print(graph.last_trace.id)`}</Code>
            <p>
              Each graph node becomes a span; spans you open inside node functions with{" "}
              <code className="font-mono">tracelens.span(...)</code> nest under the node, and model/tool calls made in the
              node nest under it too. Conditional-edge routers are recorded with their routing decision as output.
            </p>
          </Section>

          <Section id="otel" title="OpenTelemetry">
            <Code>{`from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from tracelens.otel import TraceLensSpanExporter

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(
    TraceLensSpanExporter(endpoint="http://localhost:8000", application="my-app")))`}</Code>
            <p>
              Existing OpenTelemetry instrumentation is converted on export: GenAI semantic-convention attributes (
              <code className="font-mono">gen_ai.operation.name</code>, <code className="font-mono">gen_ai.request.model</code>,{" "}
              <code className="font-mono">gen_ai.usage.*</code>, <code className="font-mono">gen_ai.tool.*</code>) map to
              LLM and tool spans; set <code className="font-mono">tracelens.span_type</code> on any span to choose its type.
            </p>
          </Section>

          <Section id="propagation" title="Cross-service propagation">
            <Code>{`# caller
headers = {}
tracelens.inject(headers, trace.id, span.id)       # W3C traceparent + tracestate
httpx.post(url, headers=headers, json=payload)

# callee
with client.trace("worker", headers=request.headers) as trace:   # joins the same trace
    ...`}</Code>
          </Section>

          <Section id="api" title="HTTP ingestion API">
            <p>Any language can send traces. The endpoint upserts by id, so spans can be sent when they start and again when they end.</p>
            <Code lang="http">{`POST /api/v1/traces
{
  "trace": {"id": "…uuid…", "name": "customer_query", "application": "support-bot",
            "status": "success", "input": "…", "output": "…", "metadata": {"execution_mode": "real"}},
  "spans": [{
    "id": "…uuid…", "parent_span_id": null, "name": "chat", "span_type": "llm_invocation",
    "status": "success", "start_time": "2026-01-01T12:00:00Z", "end_time": "2026-01-01T12:00:01Z",
    "input": {…}, "output": {…}, "metadata": {…},
    "llm": {"model": "…", "system_prompt": "…", "tool_calls": [{"name": "…", "arguments": {…}}]},
    "events": [{"name": "retry", "timestamp": "…", "attributes": {…}}]
  }]
}`}</Code>
            <Code lang="text">{`GET /api/v1/traces?q=&status=&application=&span_type=&has_errors=&limit=&offset=
GET /api/v1/traces/{trace_id}              GET /api/v1/traces/{trace_id}/spans
GET /api/v1/spans/{span_id}                GET /api/v1/traces/{trace_id}/events
GET /api/v1/traces/{trace_id}/graph        GET /api/v1/traces/{trace_id}/diagnostics
GET /api/v1/traces/{trace_id}/rag          GET /api/v1/traces/{trace_id}/stream   (SSE)`}</Code>
          </Section>

          <Section id="demo" title="Demo agent">
            <Code lang="bash">{`python demo/agent.py --scenario all            # deterministic mock model, no API key
python demo/agent.py --scenario order --live   # stream a run into an open debugger
OPENAI_API_KEY=… python demo/agent.py --provider openai --scenario password
python demo/agent.py --provider local --base-url http://localhost:11434/v1 --model llama3.1`}</Code>
            <p>
              Mock runs are tagged <code className="font-mono">execution_mode=mock</code> and every mock LLM span is marked,
              so they are never confused with real model executions.
            </p>
          </Section>
        </div>
      </div>
    </div>
  );
}
