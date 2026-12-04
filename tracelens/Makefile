.PHONY: up down demo backend frontend test test-backend test-frontend

up:            ## start postgres + API + UI (http://localhost:3000)
	docker compose up --build -d

down:
	docker compose down

demo:          ## generate demo traces (mock model, no API key)
	python demo/agent.py --scenario all

backend:       ## run the API locally (needs TRACELENS_DATABASE_URL)
	cd backend && uvicorn app.main:app --reload --port 8000

frontend:      ## run the UI dev server (http://localhost:5173, proxies /api to :8000)
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:  ## set TRACELENS_TEST_DATABASE_URL to run against PostgreSQL
	cd backend && python -m pytest

test-frontend:
	cd frontend && npx tsc -b && npx vitest run
