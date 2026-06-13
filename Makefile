# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Makefile
# Run `make help` to see all available commands.
# ─────────────────────────────────────────────────────────────────────────────

.PHONY: help up down logs ps api verify-week1 clean

# ── Colours ──────────────────────────────────────────────────────────────────
CYAN  := \033[36m
RESET := \033[0m

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	awk 'BEGIN {FS = ":.*?## "}; {printf "$(CYAN)%-20s$(RESET) %s\n", $$1, $$2}'

# ── Docker ────────────────────────────────────────────────────────────────────
up: ## Start PostgreSQL + Redis via Docker Compose
	docker compose up -d
	@echo "Waiting for PostgreSQL to be ready..."
	@sleep 3
	@docker compose ps

down: ## Stop and remove Docker containers
	docker compose down

logs: ## Tail Docker Compose logs
	docker compose logs -f

ps: ## Show running container status
	docker compose ps

# ── FastAPI Dev Server ────────────────────────────────────────────────────────
api: ## Start the FastAPI dev server (hot-reload)
	cd services/api && source .venv/bin/activate && \
	uvicorn main:app --reload --host 0.0.0.0 --port 8000

# ── Verification ──────────────────────────────────────────────────────────────
verify-week1: ## Run Week 1 verification script
	cd services/api && source .venv/bin/activate && \
	pip install asyncpg redis httpx -q && \
	python ../../scratch/week1_verify.py

# ── Cleanup ───────────────────────────────────────────────────────────────────
clean: ## Remove Docker volumes (WARNING: deletes all DB data)
	docker compose down -v
	@echo "⚠️  All Docker volumes deleted."
