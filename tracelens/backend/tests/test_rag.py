"""RAG inspection view."""

from __future__ import annotations

from tests.conftest import make_span, make_trace


def _rag(client, spans, **kw):
    payload = make_trace(spans, **kw)
    assert client.post("/api/v1/traces", json=payload).status_code == 201
    return client.get(f"/api/v1/traces/{payload['trace']['id']}/rag").json()


def _pipeline():
    user = make_span("user", "user_input", 0, 1, input="How can I reset my password?")
    retrieval = make_span("kb_search", "retrieval", 2, 10, retrieval={
        "query": "How can I reset my password?", "search_query": "reset password",
        "top_k": 3, "embedding_model": "hash-embed-64",
        "documents": [
            {"document_id": "kb-1", "score": 0.88, "content": "Passwords are reset from Settings > Security."},
            {"document_id": "kb-2", "score": 0.41, "content": "Invoices are emailed monthly."},
            {"document_id": "kb-3", "score": 0.12, "content": ""},
        ]})
    embedding = make_span("embed_query", "embedding", 3, 4, parent=retrieval["id"])
    context = make_span("context_construction", "prompt_construction", 11, 12)
    llm = make_span("llm", "llm_invocation", 13, 20, llm={
        "model": "mock", "context": ["[kb-1] Passwords are reset from Settings > Security."],
        "response_text": "Open Settings > Security."})
    final = make_span("final", "final_generation", 21, 22, output="Open Settings > Security.")
    return [user, retrieval, embedding, context, llm, final]


def test_rag_view_pipeline_and_documents(client):
    spans = _pipeline()
    view = _rag(client, spans)
    assert len(view["retrievals"]) == 1
    r = view["retrievals"][0]
    assert r["user_query"] == "How can I reset my password?"
    assert r["search_query"] == "reset password"
    assert [s["stage"] for s in r["stages"]] == [
        "user_query", "query_embedding", "vector_retrieval", "retrieved_chunks",
        "context_construction", "llm_invocation", "generated_response"]
    stage_spans = {s["stage"]: s["span_id"] for s in r["stages"]}
    assert stage_spans["query_embedding"] == spans[2]["id"]
    assert stage_spans["llm_invocation"] == spans[4]["id"]
    assert stage_spans["generated_response"] == spans[5]["id"]
    docs = {d["document_id"]: d for d in r["documents"]}
    assert docs["kb-1"]["in_context"] is True and docs["kb-1"]["in_context_source"] == "inferred"
    assert docs["kb-2"]["in_context"] is False and docs["kb-2"]["low_score"] is True
    assert docs["kb-3"]["empty"] is True
    assert r["generated_response"] == "Open Settings > Security."
    assert any("differs from the user query" in w for w in r["warnings"])
    assert any("empty content" in w for w in r["warnings"])


def test_rag_view_flags_low_scores_and_no_llm(client):
    retrieval = make_span("kb", "retrieval", 0, 5, retrieval={"query": "martian warranty", "documents": [
        {"document_id": "kb-9", "score": 0.05, "content": "Shipping times"}]})
    r = _rag(client, [retrieval])["retrievals"][0]
    assert r["documents"][0]["in_context"] is None
    assert r["documents"][0]["in_context_source"] == "unknown"
    assert any("below the threshold" in w for w in r["warnings"])
    assert any("No LLM invocation" in w for w in r["warnings"])


def test_rag_view_recorded_usage_wins(client):
    retrieval = make_span("kb", "retrieval", 0, 5, retrieval={"documents": [
        {"document_id": "a", "score": 0.9, "content": "alpha", "used_in_context": False}]})
    llm = make_span("llm", "llm_invocation", 6, 8, llm={"context": "alpha"})
    doc = _rag(client, [retrieval, llm])["retrievals"][0]["documents"][0]
    assert doc["in_context"] is False and doc["in_context_source"] == "recorded"
