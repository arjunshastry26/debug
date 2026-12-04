# Contributing

## Setup

```bash
# Python (3.11+ for the backend; the SDK and demo also run on 3.10)
pip install -r backend/requirements.txt -r backend/requirements-dev.txt -e "./sdk[langgraph,otel]"

# Frontend (Node 20+)
cd frontend && npm install
```

Run the API (`cd backend && uvicorn app.main:app --reload`), the UI (`cd frontend && npm run dev`)
and seed it with `python demo/agent.py --scenario all`.

## Tests

```bash
cd backend && python -m pytest                     # SQLite in-memory
TRACELENS_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/tracelens_test \
  python -m pytest                                 # PostgreSQL (what CI runs)
cd frontend && npx tsc -b && npx vitest run
```

## Guidelines

* TraceLens shows **recorded, observable** execution. Do not add features that claim to reveal
  a model's hidden reasoning.
* Diagnostics must be deterministic and cite the recorded evidence they are based on.
* The graph, timeline and inspector are built only from stored spans; never hard-code nodes.
* Keep the scope on debugging traces: no billing, cost dashboards or general APM features.
* New span fields go through `backend/app/schemas/ingest.py` (validation) and the SDK's
  `Span.to_payload()`; add tests for both.
