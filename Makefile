# HackRitual — developer convenience targets
# Requires: uv (https://docs.astral.sh/uv/)
# Run from the repo root.
#
# Quick start:
#   make install-dev   # create .venv and install all deps
#   make test          # run the test suite
#   make serve         # start the dev server

UV := $(shell command -v uv 2>/dev/null || echo ~/.local/bin/uv)
BACKEND := src/backend
ENV_FILE := $(if $(wildcard .env),--env-file ../../.env,)
RUN := $(UV) run --locked $(ENV_FILE)

.PHONY: help install install-dev test test-backend test-mcp test-browser serve migrate health info lint fmt api-docs check-api

help:
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*##"}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install:       ## Install production dependencies via uv
	cd $(BACKEND) && $(UV) sync --locked

install-dev:   ## Install all dependencies including dev/test tools
	cd $(BACKEND) && $(UV) sync --locked --extra dev

test: test-backend  ## Run all tests

test-backend:  ## Run the backend test suite via uv
	cd $(BACKEND) && $(UV) run --locked --extra dev python -m pytest -v

test-mcp:      ## Rehearse the optional agent server over stdio
	cd $(BACKEND) && $(UV) run --locked --extra dev --extra mcp python -m pytest -q tests/test_agent_mcp.py

test-browser:  ## Test the built frontend with a disposable event (requires Chromium)
	cd $(BACKEND) && $(UV) run --locked --extra dev python ../../tools/tests/run_journeys.py

api-docs:      ## Update the OpenAPI snapshot and Markdown reference
	cd $(BACKEND) && $(UV) run --locked --extra dev python ../../tools/docs/gen_api_reference.py --from-app

check-api:     ## Fail if the API contract or reference has drifted
	cd $(BACKEND) && $(UV) run --locked --extra dev python ../../tools/docs/gen_api_reference.py --check

serve:         ## Start the dev server with hot-reload on port 7860
	cd $(BACKEND) && $(RUN) hackritual serve --reload

migrate:       ## Run Alembic migrations (upgrade head)
	cd $(BACKEND) && $(RUN) hackritual migrate

health:        ## Check health of the running server (localhost:7860)
	cd $(BACKEND) && $(RUN) hackritual health

info:          ## Print current configuration (secrets masked)
	cd $(BACKEND) && $(RUN) hackritual info

lint:          ## Run ruff linter
	cd $(BACKEND) && $(UV) run --locked --extra dev ruff check app tests scripts/hackritual_mcp.py ../../plugins/hackritual/scripts

fmt:           ## Run ruff formatter
	cd $(BACKEND) && $(UV) run --locked --extra dev ruff format app tests
