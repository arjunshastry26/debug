"""Tools and a tiny in-memory knowledge base for the TraceLens demo agent.

Everything here is deterministic so the demo produces identical traces on every run.
Spans opened inside tools (embedding, retrieval) nest under the tool's span.
"""

from __future__ import annotations

import ast
import hashlib
import math
import operator
import re
import time

from langchain_core.tools import tool

import tracelens

# --------------------------------------------------------------------------- knowledge base

KNOWLEDGE_BASE: list[dict[str, str]] = [
    {"id": "kb-001", "title": "Resetting your password",
     "text": "To reset your password, open Settings > Security and choose 'Reset password'. "
             "A reset link is emailed to you and expires after 30 minutes."},
    {"id": "kb-002", "title": "Two-factor authentication",
     "text": "Enable two-factor authentication under Settings > Security > 2FA. "
             "Recovery codes should be stored somewhere safe."},
    {"id": "kb-003", "title": "Shipping times",
     "text": "Standard shipping takes 3-5 business days. Express shipping takes 1-2 business days "
             "and is available for orders placed before 2pm."},
    {"id": "kb-004", "title": "Return policy",
     "text": "Items can be returned within 30 days of delivery. Refunds are issued to the original "
             "payment method within 5 business days of receiving the return."},
    {"id": "kb-005", "title": "Warranty",
     "text": "All Nimbus devices include a one-year limited warranty covering manufacturing defects. "
             "Accidental damage is not covered."},
    {"id": "kb-006", "title": "Billing cycles",
     "text": "Subscriptions are billed monthly on the day you signed up. Invoices are emailed "
             "and available under Account > Billing."},
    {"id": "kb-007", "title": "Changing your email address",
     "text": "Change your account email under Settings > Profile. You must confirm the new "
             "address before it becomes active."},
    {"id": "kb-008", "title": "Empty placeholder", "text": ""},
]

EMBEDDING_MODEL = "hashing-bow-128 (deterministic, local)"
DIMENSIONS = 128
SCORE_THRESHOLD = 0.35
TOP_K = 3
_STOPWORDS = {"the", "a", "an", "to", "of", "and", "or", "is", "are", "my", "your", "i", "how",
              "do", "does", "can", "what", "on", "for", "in", "it", "be", "you", "with", "this"}


def _tokens(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS]
    return [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words]


def embed(text: str) -> list[float]:
    """Deterministic hashed bag-of-words embedding (stand-in for a real model)."""
    vec = [0.0] * DIMENSIONS
    for token in _tokens(text):
        h = int(hashlib.md5(token.encode()).hexdigest(), 16)
        vec[h % DIMENSIONS] += 1.0 if (h >> 8) % 2 == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


_INDEX = [(doc, embed(doc["title"] + " " + doc["text"])) for doc in KNOWLEDGE_BASE]


def vector_search(query: str, k: int = TOP_K) -> list[dict]:
    """Embed the query and rank knowledge-base chunks, recording both steps as spans."""
    with tracelens.span("embed_query", "embedding", input={"text": query}) as span:
        vector = embed(query)
        span.set_metadata(model=EMBEDDING_MODEL, dimensions=DIMENSIONS)
        span.set_output({"dimensions": len(vector), "preview": [round(v, 3) for v in vector[:8]]})
    with tracelens.span("vector_search", "retrieval", input={"query": query, "k": k}) as span:
        scored = sorted(
            ({"document_id": doc["id"], "content": doc["text"], "score": round(max(0.0, _cosine(vector, emb)), 4),
              "metadata": {"title": doc["title"], "source": "nimbus-help-center"}} for doc, emb in _INDEX),
            key=lambda d: d["score"], reverse=True,
        )[:k]
        span.record_retrieval(query=query, search_query=query, documents=scored, top_k=k,
                              score_threshold=SCORE_THRESHOLD, embedding_model=EMBEDDING_MODEL,
                              vector_store="in-memory")
        span.set_output({"document_ids": [d["document_id"] for d in scored]})
        return scored


# --------------------------------------------------------------------------- tools

ORDERS = {
    "1042": {"status": "shipped", "carrier": "UPS", "eta": "2026-12-08", "items": ["Nimbus Hub", "USB-C cable"]},
    "2077": {"status": "processing", "carrier": None, "eta": "2026-12-12", "items": ["Nimbus Cam"]},
}


class OrderNotFoundError(LookupError):
    pass


@tool
def get_order_status(order_id: str) -> dict:
    """Look up the shipping status of an order by its numeric order id."""
    time.sleep(0.04)
    if order_id not in ORDERS:
        raise OrderNotFoundError(f"order {order_id!r} does not exist")
    return {"order_id": order_id, **ORDERS[order_id]}


@tool
def search_knowledge_base(query: str) -> str:
    """Search the Nimbus help center for passages relevant to the query."""
    hits = vector_search(query)
    with tracelens.span("filter_by_score", "custom", input={"threshold": SCORE_THRESHOLD}) as span:
        kept = [h for h in hits if h["score"] >= SCORE_THRESHOLD and h["content"]]
        span.set_output({"kept": [h["document_id"] for h in kept],
                         "dropped": [h["document_id"] for h in hits if h not in kept]})
    retrieval = _find_span("vector_search")
    if retrieval is not None:
        retrieval.mark_documents_used(h["document_id"] for h in kept)
    if not kept:
        return "NO_RELEVANT_DOCUMENTS"
    return "\n\n".join(f"[{h['document_id']}] {h['metadata']['title']}: {h['content']}" for h in kept)


_SAFE_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
             ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg}


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
        return _SAFE_OPS[type(node.op)](_eval(node.operand))
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:60]}")


@tool
def calculator(expression: str) -> float:
    """Evaluate an arithmetic expression such as '0.175 * 2340'."""
    return round(_eval(ast.parse(expression, mode="eval").body), 6)


TOOLS = [get_order_status, search_knowledge_base, calculator]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def tool_schema(name: str) -> dict:
    return TOOLS_BY_NAME[name].tool_call_schema.model_json_schema()


def _find_span(name: str):
    """Most recent span with this name under the current span (the tool's span)."""
    current = tracelens.current_span()
    if current is None:
        return None
    for span in reversed(list(current.trace.spans.values())):
        if span.name == name and span.parent is current:
            return span
    return None
