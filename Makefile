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

.PHONY: help install app-a app-b api web mcp pbt test test-unit test-integration test-e2e \
        lint typecheck format migrate db-reset seed-demo

help: ## List available targets
	@awk 'BEGIN {FS = ":.*## "; printf "KINSHIP make targets:\n\n"} \
	     /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Install Python deps (all groups) and pre-commit hooks
	$(UV) sync --all-groups
	@if [ -d .git ]; then $(RUN) pre-commit install; else echo "skip pre-commit install: not a git repo yet"; fi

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

pbt: ## Run the property-based suites in .kiro/pbt and tests/pbt
	$(PYTEST) $(PBT_FILES) tests/pbt

test: ## Run unit, integration, and property tests
	$(PYTEST) tests/unit tests/integration tests/pbt $(PBT_FILES)

test-unit: ## Run unit tests
	$(PYTEST) tests/unit

test-integration: ## Run full-graph integration tests
	$(PYTEST) tests/integration

test-e2e: ## Run Playwright end-to-end tests (needs a running stack)
	$(UV) sync --group e2e
	$(RUN) playwright install chromium
	$(PYTEST) tests/e2e -m e2e

lint: ## Lint and check formatting with ruff
	$(RUN) ruff check .
	$(RUN) ruff format --check .

typecheck: ## Type-check with pyright (strict)
	$(RUN) pyright

format: ## Auto-fix lint issues and format with ruff
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

migrate: ## Apply Alembic migrations to DATABASE_URL
	@mkdir -p var
	$(RUN) alembic upgrade head

db-reset: ## Delete local dev SQLite, checkpoints, and vector store, then migrate (CONFIRM=yes)
	@if [ "$${CONFIRM:-}" != "yes" ]; then \
	  echo "This deletes ./var/*.sqlite and ./chromadb_local. Re-run with CONFIRM=yes."; exit 1; fi
	rm -f var/*.sqlite var/*.sqlite-wal var/*.sqlite-shm
	rm -rf chromadb_local
	$(MAKE) migrate

seed-demo: ## Load synthetic demo subjects for both apps
	$(RUN) python scripts/seed_demo.py
