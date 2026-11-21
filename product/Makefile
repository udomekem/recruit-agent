# Thin wrappers over Python entry points. Run from product/ inside Ubuntu (WSL2).
UV ?= uv

.PHONY: help local-env up down services logs migrate test lint typecheck eval eval-full eval-rubric eval-cv eval-score eval-reject eval-selftest smoke ci demo-seed demo-seed-offline demo-inbox dashboard-check e2e eval-match eval-screen eval-transcript eval-booking regrade demo-tenant vapi-setup tunnel demo-call

help:
	@grep -E '^[a-z-]+:' Makefile | cut -d: -f1

local-env:     ## once, after cp .env.example .env: generate local-only secrets (token, MinIO)
	python3 scripts/init_local_env.py

up:            ## start API, worker, Postgres, Redis, MinIO
	docker compose up -d --build --wait

down:
	docker compose down

services:      ## start only Postgres and Redis (for tests)
	docker compose up -d --wait postgres redis

logs:
	docker compose logs -f api worker

migrate:
	$(UV) run alembic upgrade head

test:          ## needs Postgres and Redis (make services)
	$(UV) run pytest -q

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy app evals

typecheck:
	$(UV) run mypy app evals

eval:          ## fast suite (every PR)
	$(UV) run python -m evals run --suite fast

eval-full:     ## full suite (nightly)
	$(UV) run python -m evals run --suite full

eval-selftest: ## passes only if the planted regression makes the gate fail
	$(UV) run python -m evals run --suite selftest
	$(UV) run python -m evals run --suite selftest-score
	$(UV) run python -m evals run --suite selftest-reject

smoke:         ## one real LLM call (needs ANTHROPIC_API_KEY); prints the trace URL
	$(UV) run python -m app.cli smoke

ci: lint test eval eval-selftest

eval-rubric:   ## rubric builder with the real model (kie.ai DeepSeek, about $0.05)
	$(UV) run python -m evals run --suite rubric

eval-cv:       ## CV parser and redaction with the real model (kie.ai DeepSeek)
	$(UV) run python -m evals run --suite cv

eval-reject:   ## rejection writer, judge, fairness, injection (real models, about $$0.40)
	$(UV) run python -m evals run --suite reject

eval-score:    ## CV scorer, fairness, injection with the real model (kie.ai DeepSeek, about $$0.40)
	$(UV) run python -m evals run --suite score

demo-seed-offline: ## demo jobs and 95 synthetic candidates, no model (needs make up)
	$(UV) run python -m scripts.demo_seed --offline

demo-seed:     ## demo jobs through the API with the real model (about $$0.15; needs make up)
	$(UV) run python -m scripts.demo_seed --real

dashboard-check: ## dashboard type check, unit tests, secret check (in Docker)
	docker run --rm -u "$$(id -u):$$(id -g)" -e HOME=/tmp -e NEXT_TELEMETRY_DISABLED=1 -v "$$PWD/dashboard":/app -w /app node:22-alpine sh -c "npm ci --no-audit --no-fund >/dev/null && npx next typegen >/dev/null && npx tsc --noEmit && npx vitest run && node scripts/check-public-env.mjs"

e2e:           ## dashboard browser tests in the Playwright image (needs make up)
	bash scripts/e2e.sh

demo-inbox:    ## email three synthetic CVs to the local test inbox (needs make up and the test inbox connected)
	$(UV) run python -m scripts.demo_inbox
eval-match: ## Job matcher evals with the real model (phase 5B, about $0.10)
	uv run python -m evals run --suite match

eval-screen:   ## screening call simulator: 10 personas x 3 runs + fairness + judge (real models, about $$0.60, ~20 min)
	$(UV) run python -m evals run --suite screen

eval-transcript: ## transcript scorer: 20 calls x 3, fairness pairs, injection twins (real model, about $$0.25)
	$(UV) run python -m evals run --suite transcript

vapi-setup:    ## create or update the Vapi assistant for voice calls (needs VAPI_PRIVATE_KEY, VAPI_SERVER_URL)
	$(UV) run python -m scripts.vapi_setup

tunnel:        ## public URL for Vapi to reach the local API (Cloudflare quick tunnel), then updates the assistant
	bash scripts/tunnel.sh

demo-call:     ## shortlist one demo candidate and print their call link (needs make up)
	$(UV) run python -m scripts.demo_call

regrade:       ## re-grade a sample of live rejection emails and call transcripts once (real models)
	$(UV) run python -c "import asyncio; from app.config import get_settings; from app.db.session import make_engine, make_sessionmaker; from app.ops.regrade import run_regrade; s = get_settings(); print(asyncio.run(run_regrade(make_sessionmaker(make_engine(s.database_url)), s)))"

eval-booking:  ## booking call simulator: 7 personas x 3 (real models, about $$0.05, ~10 min)
	$(UV) run python -m evals run --suite booking

demo-tenant:   ## create the public demo's jobs (phase 10), then DEMO_MODE=true and open /try
	$(UV) run python -m scripts.demo_tenant
