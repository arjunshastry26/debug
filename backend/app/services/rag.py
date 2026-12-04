"""Build the RAG inspection view for each retrieval operation in a trace.

For every retrieval span we reconstruct the recorded pipeline
(user query -> query embedding -> vector retrieval -> retrieved chunks -> context
construction -> LLM invocation -> generated response) from the spans around it, and
determine which retrieved documents actually reached the model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.models import Span, Trace
from app.schemas.read import RagDocumentView, RagRetrievalView, RagStage, TraceRagView
from app.services.diagnostics import _llm_inputs_text
from app.services.textmatch import contains_snippet, is_empty

_QUERY_KEYS = ("query", "question", "input", "user_query", "message", "text")


def _extract_query(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in _QUERY_KEYS:
            if isinstance(value.get(key), str):
                return value[key]
        messages = value.get("messages")
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict) and message.get("role") in ("user", "human"):
                    content = message.get("content")
                    if isinstance(content, str):
                        return content
    return None


def _stage(stage: str, span: Span | None, summary: str | None = None) -> RagStage:
    return RagStage(
        stage=stage,
        span_id=span.id if span else None,
        span_name=span.name if span else None,
        status=span.status if span else None,
        summary=summary,
    )


def _brief(value: Any, limit: int = 140) -> str | None:
    if is_empty(value):
        return None
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_rag_view(trace: Trace, spans: Sequence[Span], low_score_threshold: float) -> TraceRagView:
    ordered = sorted(spans, key=lambda s: (s.start_time, s.sequence))
    views: list[RagRetrievalView] = []

    for index, span in enumerate(ordered):
        if span.span_type != "retrieval":
            continue
        details = span.retrieval or {}
        threshold = details.get("score_threshold") or low_score_threshold
        before = ordered[:index]
        after = [s for s in ordered[index + 1:] if s.parent_span_id != span.id or s.span_type != "embedding"]

        user_span = next((s for s in reversed(before) if s.span_type == "user_input"), None)
        user_query = (
            (_extract_query(user_span.input) or _extract_query(user_span.output)) if user_span else None
        ) or _extract_query(trace.input) or details.get("query")
        search_query = details.get("search_query") or details.get("query") or _extract_query(span.input)

        embedding = next(
            (s for s in ordered if s.span_type == "embedding" and s.parent_span_id == span.id), None
        ) or next(
            (s for s in reversed(before) if s.span_type == "embedding" and s.parent_span_id == span.parent_span_id),
            None,
        )
        end = span.end_time or span.start_time
        context_span = next(
            (s for s in after if s.span_type == "prompt_construction" and s.start_time >= end), None
        )
        llm_span = next(
            (s for s in after if s.span_type == "llm_invocation" and s.start_time >= end), None
        )
        final_span = next(
            (s for s in after if s.span_type == "final_generation" and s.start_time >= end), None
        )

        haystack = _llm_inputs_text(llm_span) if llm_span else ""
        if context_span is not None:
            haystack += " " + _llm_inputs_text(context_span) + " " + str(context_span.output or "").lower()

        documents: list[RagDocumentView] = []
        for doc in span.documents:
            if doc.used_in_context is not None:
                in_context, source = doc.used_in_context, "recorded"
            elif llm_span is not None:
                in_context = contains_snippet(haystack, doc.content) or doc.document_id.lower() in haystack
                source = "inferred"
            else:
                in_context, source = None, "unknown"
            documents.append(
                RagDocumentView(
                    id=doc.id,
                    document_id=doc.document_id,
                    rank=doc.rank,
                    score=doc.score,
                    content=doc.content,
                    metadata=doc.attributes,
                    in_context=in_context,
                    in_context_source=source,
                    low_score=doc.score is not None and doc.score < threshold,
                    empty=is_empty(doc.content),
                )
            )

        warnings: list[str] = []
        if span.status == "error":
            warnings.append("Retrieval failed: " + str((span.error or {}).get("message") or "unknown error"))
        elif not documents:
            warnings.append("No documents were retrieved.")
        else:
            if all(d.low_score for d in documents if d.score is not None) and any(
                d.score is not None for d in documents
            ):
                warnings.append(f"All scored documents are below the threshold {threshold}.")
            empties = sum(1 for d in documents if d.empty)
            if empties:
                warnings.append(f"{empties} retrieved document(s) have empty content.")
            if all(d.in_context is False for d in documents):
                warnings.append("None of the retrieved documents reached the model's context.")
        if llm_span is None:
            warnings.append("No LLM invocation was recorded after this retrieval.")
        if search_query and user_query and search_query.strip().lower() != user_query.strip().lower():
            warnings.append("The search query differs from the user query (query rewriting).")

        llm = (llm_span.llm or {}) if llm_span else {}
        response = None
        if final_span is not None and not is_empty(final_span.output):
            response = final_span.output
        elif llm_span is not None:
            response = llm.get("response_text") or llm_span.output

        used = sum(1 for d in documents if d.in_context)
        views.append(
            RagRetrievalView(
                span_id=span.id,
                span_name=span.name,
                status=span.status,
                user_query=user_query,
                search_query=search_query,
                top_k=details.get("top_k"),
                score_threshold=threshold,
                embedding_model=details.get("embedding_model"),
                documents=documents,
                stages=[
                    _stage("user_query", user_span, _brief(user_query)),
                    _stage("query_embedding", embedding,
                           details.get("embedding_model") or (embedding.name if embedding else None)),
                    _stage("vector_retrieval", span, _brief(search_query)),
                    _stage("retrieved_chunks", span, f"{len(documents)} document(s)"),
                    _stage("context_construction", context_span,
                           f"{used} of {len(documents)} document(s) in context"),
                    _stage("llm_invocation", llm_span, llm.get("model")),
                    _stage("generated_response", final_span or llm_span, _brief(response)),
                ],
                llm_span_id=llm_span.id if llm_span else None,
                llm_context=llm.get("context") if llm_span else None,
                generated_response=response,
                warnings=warnings,
            )
        )
    return TraceRagView(trace_id=trace.id, low_score_threshold=low_score_threshold, retrievals=views)
