# KINSHIP developer commands. Run `make help` for the list.
# Requires: uv (https://docs.astral.sh/uv/). Node 22+ only for `make web`.

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV        ?= uv
RUN       := $(UV) run
PYTEST    := $(RUN) pytest
PBT_FILES := .kiro/pbt/triage-invariants.py .kiro/pbt/teach-back-properties.py \
             .kiro/pbt/med-safety-properties.py .kiro/pbt/citation-properties.py
API_HOST  ?= 127.0.0.1
API_PORT  ?= 8000

VERCEL    := npx --yes vercel@67.0.0
MODAL     := $(UV) run --group deploy modal
MODAL_ENV ?= main

.PHONY: help install models app-a app-b api web mcp pbt test-pbt test test-unit test-integration \
        test-e2e test-e2e-frontend lint typecheck format migrate migrate-prod db-reset seed-demo \
        supabase-sql cron deploy deploy-check deploy-backend deploy-frontend deploy-fly

help: ## List available targets
	@awk 'BEGIN {FS = ":.*## "; printf "KINSHIP make targets:\n\n"} \
	     /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install Python deps (all groups) and pre-commit hooks
	$(UV) sync --all-groups
	@if [ -d .git ]; then $(RUN) pre-commit install; else echo "skip pre-commit install: not a git repo yet"; fi
	$(MAKE) models

models: ## Download the local embedding model once (MiniLM, about 80 MB)
	$(RUN) python scripts/fetch_models.py

app-a: ## Run App A, Family Caregiver Copilot
	$(RUN) python -m kinship.apps.a_family_caregiver

app-b: ## Run App B, Post-Discharge Continuity Navigator
	$(RUN) python -m kinship.apps.b_post_discharge

api: ## Run the FastAPI backend with reload
	$(RUN) uvicorn kinship.api.main:app --reload --host $(API_HOST) --port $(API_PORT)

web: ## Run the Next.js frontend dev server
	npm --prefix frontend run dev

mcp: ## Run the KINSHIP tool registry as an MCP server (stdio)
	$(RUN) python -m kinship.skeleton.tools.mcp_server --transport stdio

pbt: test-pbt ## Alias for test-pbt

test-pbt: ## Run every property-based suite (.kiro/pbt, bound to production code)
	$(PYTEST) $(PBT_FILES) -m "not e2e"

test: ## Run unit, integration, and property tests
	$(PYTEST) tests/unit tests/integration $(PBT_FILES)

test-unit: ## Run unit tests
	$(PYTEST) tests/unit

test-integration: ## Run full-graph integration tests
	$(PYTEST) tests/integration

test-e2e: ## Playwright E2E against E2E_WEB_URL/E2E_API_URL (staging); needs E2E_AUTH_SECRET
	$(UV) sync --group dev --group e2e
	$(RUN) playwright install chromium
	$(PYTEST) tests/e2e -m e2e -p no:randomly

test-e2e-frontend: ## Frontend Playwright E2E (frontend/e2e) against the same environment
	npm --prefix frontend run e2e

lint: ## Lint and check formatting with ruff
	$(RUN) ruff check .
	$(RUN) ruff format --check .

typecheck: ## Type-check with pyright (strict)
	$(RUN) pyright

format: ## Auto-fix lint issues and format with ruff
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

migrate: ## Apply Alembic migrations and checkpoint tables to DATABASE_URL
	@mkdir -p var
	$(RUN) alembic upgrade head
	$(RUN) python -m kinship.skeleton.checkpoint

migrate-prod: ## Migrate the Supabase database in SUPABASE_DATABASE_URL (prod or staging)
	@if [ -z "$${SUPABASE_DATABASE_URL:-}" ]; then echo "SUPABASE_DATABASE_URL is not set"; exit 1; fi
	DATABASE_URL="$$SUPABASE_DATABASE_URL" KINSHIP_ENV=prod VECTOR_BACKEND=pgvector \
	  $(RUN) alembic upgrade head
	DATABASE_URL="$$SUPABASE_DATABASE_URL" KINSHIP_ENV=prod VECTOR_BACKEND=pgvector \
	  $(RUN) python -m kinship.skeleton.checkpoint

supabase-sql: ## Regenerate deploy/supabase.sql from the Alembic migrations
	$(RUN) python scripts/render_supabase_sql.py

cron: ## Fire cron hooks due in the last 15 minutes (what the Modal periodic function runs)
	$(RUN) python -m kinship.api.cron --window-minutes 15

deploy: deploy-check migrate-prod deploy-backend deploy-frontend ## Migrate Supabase, deploy API to Modal and web to Vercel

deploy-check: ## Fail early when deploy credentials are missing (names only, never values)
	@missing=""; \
	for name in SUPABASE_DATABASE_URL VERCEL_TOKEN VERCEL_ORG_ID VERCEL_PROJECT_ID; do \
	  if [ -z "$${!name:-}" ]; then missing="$$missing $$name"; fi; done; \
	if [ -z "$${MODAL_TOKEN_ID:-}" ] && [ ! -f "$$HOME/.modal.toml" ]; then missing="$$missing MODAL_TOKEN_ID/MODAL_TOKEN_SECRET"; fi; \
	if [ -n "$$missing" ]; then echo "missing deploy settings:$$missing"; exit 1; fi

deploy-backend: ## Deploy the API to Modal (environment MODAL_ENV, secret kinship-prod)
	$(MODAL) deploy --env $(MODAL_ENV) deploy/modal.py

deploy-frontend: ## Deploy the Next.js app to Vercel production
	cd frontend && $(VERCEL) pull --yes --environment=production --token "$$VERCEL_TOKEN"
	cd frontend && $(VERCEL) build --prod --local-config ../deploy/vercel.json --token "$$VERCEL_TOKEN"
	cd frontend && $(VERCEL) deploy --prebuilt --prod --local-config ../deploy/vercel.json --token "$$VERCEL_TOKEN"

deploy-fly: ## Deploy the API to Fly.io (backup target)
	flyctl deploy --config deploy/fly.toml --remote-only

db-reset: ## Drop all tables (alembic downgrade base), clear the dev vector store, migrate (CONFIRM=yes)
	@if [ "$${CONFIRM:-}" != "yes" ]; then \
	  echo "This drops every table in DATABASE_URL and deletes ./chromadb_local. Re-run with CONFIRM=yes."; exit 1; fi
	@mkdir -p var
	$(RUN) alembic downgrade base
	rm -rf chromadb_local
	$(RUN) alembic upgrade head

seed-demo: ## Load synthetic demo subjects for both apps
	$(RUN) python scripts/seed_demo.py
