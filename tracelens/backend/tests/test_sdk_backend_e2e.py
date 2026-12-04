"""SDK -> backend end to end, including the OpenTelemetry exporter bridge."""

from __future__ import annotations

from tracelens import TraceLens


def backend_transport(client):
    def send(payload):
        response = client.post("/api/v1/traces", json=payload)
        assert response.status_code == 201, response.text

    return send


def test_sdk_trace_persisted_with_hierarchy(client):
    tl = TraceLens(transport=backend_transport(client), background=False, application="e2e")
    with tl.trace("customer_query", input="Where is my order?", metadata={"execution_mode": "mock"}) as trace:
        with trace.span("prompt_construction") as p:
            p.set_output("prompt text")
        with trace.span("llm_invocation") as llm:
            llm.record_llm(model="mock", tool_calls=[{"name": "lookup", "args": {"order_id": "1"}}])
            with trace.span("tool_execution") as tool:
                tool.record_tool("lookup", arguments={"order_id": "1"}, result="shipped")
    detail = client.get(f"/api/v1/traces/{trace.id}").json()
    assert detail["application"] == "e2e" and detail["span_count"] == 3
    spans = {s["name"]: s for s in client.get(f"/api/v1/traces/{trace.id}/spans").json()["items"]}
    assert spans["tool_execution"]["parent_span_id"] == spans["llm_invocation"]["id"]
    assert spans["tool_execution"]["tool"]["result"] == "shipped"
    assert spans["llm_invocation"]["duration_ms"] >= spans["tool_execution"]["duration_ms"]


def test_sdk_live_mode_against_backend(client):
    tl = TraceLens(transport=backend_transport(client), background=False, mode="live")
    with tl.trace("live") as trace:
        with trace.span("step") as step:
            mid = client.get(f"/api/v1/spans/{step.id}").json()
            assert mid["status"] == "running"
            assert client.get(f"/api/v1/traces/{trace.id}").json()["status"] == "running"
    final = client.get(f"/api/v1/traces/{trace.id}").json()
    assert final["status"] == "success" and final["span_count"] == 1


def test_sdk_exception_trace_persisted(client):
    tl = TraceLens(transport=backend_transport(client), background=False)
    try:
        with tl.trace("failing") as trace:
            with trace.span("tool_execution") as tool:
                tool.record_tool("divide", arguments={"a": 1, "b": 0})
                raise ZeroDivisionError("division by zero")
    except ZeroDivisionError:
        pass
    detail = client.get(f"/api/v1/traces/{trace.id}").json()
    assert detail["status"] == "error" and detail["error_count"] == 1
    span = client.get(f"/api/v1/traces/{trace.id}/spans").json()["items"][0]
    assert span["error"]["type"] == "ZeroDivisionError"


def test_opentelemetry_exporter_bridge(client):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    from tracelens.otel import TraceLensSpanExporter

    exporter = TraceLensSpanExporter(application="otel-app", transport=type(
        "T", (), {"send": staticmethod(backend_transport(client))})())
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")

    with tracer.start_as_current_span("handle_request") as root:
        with tracer.start_as_current_span("chat gpt-4o") as llm:
            llm.set_attribute("gen_ai.operation.name", "chat")
            llm.set_attribute("gen_ai.request.model", "gpt-4o")
            llm.set_attribute("gen_ai.provider.name", "openai")
            llm.set_attribute("gen_ai.request.temperature", 0.2)
            llm.set_attribute("gen_ai.usage.input_tokens", 12)
        try:
            with tracer.start_as_current_span("execute_tool lookup") as tool:
                tool.set_attribute("gen_ai.operation.name", "execute_tool")
                tool.set_attribute("gen_ai.tool.name", "lookup")
                tool.set_attribute("gen_ai.tool.call.arguments", '{"id": 1}')
                raise RuntimeError("lookup failed")
        except RuntimeError:
            pass
    trace_id = format(root.get_span_context().trace_id, "032x")
    import uuid

    trace_uuid = str(uuid.UUID(hex=trace_id))
    detail = client.get(f"/api/v1/traces/{trace_uuid}").json()
    assert detail["name"] == "handle_request" and detail["application"] == "otel-app"
    spans = {s["name"]: s for s in client.get(f"/api/v1/traces/{trace_uuid}/spans").json()["items"]}
    root_id = spans["handle_request"]["id"]
    assert spans["chat gpt-4o"]["parent_span_id"] == root_id
    assert spans["chat gpt-4o"]["span_type"] == "llm_invocation"
    assert spans["chat gpt-4o"]["llm"]["model"] == "gpt-4o"
    assert spans["chat gpt-4o"]["llm"]["token_usage"] == {"input_tokens": 12}
    tool = spans["execute_tool lookup"]
    assert tool["span_type"] == "tool_execution" and tool["status"] == "error"
    assert tool["tool"]["arguments"] == {"id": 1}
    assert tool["error"]["message"] == "lookup failed"
