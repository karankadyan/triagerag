# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Makefile
# Run `make help` to see all available commands.
# ─────────────────────────────────────────────────────────────────────────────

.PHONY: help \
        up down logs ps clean \
        prod-up prod-down prod-logs prod-ps prod-restart \
        api worker migrate shell \
        backup restore status \
        verify-week1

PROD_COMPOSE = docker compose -f infra/docker-compose.prod.yml
DEV_COMPOSE  = docker compose -f docker-compose.yml

# ── Colours ──────────────────────────────────────────────────────────────────
CYAN   := \033[36m
GREEN  := \033[32m
YELLOW := \033[33m
RESET  := \033[0m

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	sort | \
	awk 'BEGIN {FS = ":.*?## "}; {printf "$(CYAN)%-22s$(RESET) %s\n", $$1, $$2}'

# ─────────────────────────────────────────────────────────────────────────────
# DEV — Local development (Postgres + Redis only; apps run on host)
# ─────────────────────────────────────────────────────────────────────────────

up: ## [DEV] Start PostgreSQL + Redis via Docker Compose
	$(DEV_COMPOSE) up -d
	@echo "$(GREEN)Waiting for PostgreSQL...$(RESET)"
	@sleep 3
	$(DEV_COMPOSE) ps

down: ## [DEV] Stop and remove dev Docker containers
	$(DEV_COMPOSE) down

logs: ## [DEV] Tail dev Docker Compose logs
	$(DEV_COMPOSE) logs -f

ps: ## [DEV] Show dev container status
	$(DEV_COMPOSE) ps

clean: ## [DEV] ⚠️  Remove all Docker volumes (DELETES ALL DATA)
	$(DEV_COMPOSE) down -v
	@echo "$(YELLOW)⚠️  All dev Docker volumes deleted.$(RESET)"

# ─────────────────────────────────────────────────────────────────────────────
# PROD — Production deployment (all services in Docker)
# ─────────────────────────────────────────────────────────────────────────────

prod-up: ## [PROD] Start all production services
	@echo "$(GREEN)Starting production stack...$(RESET)"
	$(PROD_COMPOSE) up -d --build
	@echo ""
	@echo "$(GREEN)Services started. Run 'make migrate' to apply DB migrations.$(RESET)"
	@echo "$(GREEN)Run 'make status' to check all service health.$(RESET)"

prod-down: ## [PROD] Stop all production services (preserves data volumes)
	$(PROD_COMPOSE) down
	@echo "$(YELLOW)Services stopped. Data volumes preserved.$(RESET)"

prod-logs: ## [PROD] Tail production logs (all services)
	$(PROD_COMPOSE) logs -f

prod-logs-api: ## [PROD] Tail API logs only
	$(PROD_COMPOSE) logs -f api

prod-logs-worker: ## [PROD] Tail Celery worker logs only
	$(PROD_COMPOSE) logs -f worker

prod-ps: ## [PROD] Show production container status
	$(PROD_COMPOSE) ps

prod-restart: ## [PROD] Restart all production services (zero-downtime rolling restart)
	$(PROD_COMPOSE) restart

prod-clean: ## [PROD] ⚠️  Stop all services AND remove named volumes (DELETES ALL DATA)
	@echo "$(YELLOW)WARNING: This will delete ALL production data.$(RESET)"
	@read -p "Type 'yes' to confirm: " CONFIRM && [ "$$CONFIRM" = "yes" ]
	$(PROD_COMPOSE) down -v
	@echo "$(YELLOW)All production data deleted.$(RESET)"

# ─────────────────────────────────────────────────────────────────────────────
# DB & App management
# ─────────────────────────────────────────────────────────────────────────────

migrate: ## Run Alembic migrations (works for both dev and prod)
	@if $(PROD_COMPOSE) ps api 2>/dev/null | grep -q "Up"; then \
		echo "$(GREEN)Running migrations in prod container...$(RESET)"; \
		$(PROD_COMPOSE) exec api alembic upgrade head; \
	else \
		echo "$(GREEN)Running migrations locally...$(RESET)"; \
		cd services/api && .venv/bin/alembic upgrade head; \
	fi

shell: ## Open a shell in the prod API container
	$(PROD_COMPOSE) exec api /bin/bash

shell-db: ## Open psql in the prod Postgres container
	$(PROD_COMPOSE) exec postgres psql -U $${POSTGRES_USER:-medical_rag_user} -d $${POSTGRES_DB:-medical_rag}

# ─────────────────────────────────────────────────────────────────────────────
# Dev app servers
# ─────────────────────────────────────────────────────────────────────────────

api: ## [DEV] Start the FastAPI dev server (hot-reload)
	cd services/api && source .venv/bin/activate && \
	uvicorn main:app --reload --host 0.0.0.0 --port 8000

worker-dev: ## [DEV] Start Celery worker for local dev
	cd services/api && source .venv/bin/activate && \
	celery -A tasks.celery_app worker --loglevel=info --concurrency=2

start: ## [DEV] Start the entire dev stack concurrently (DB, Cache, API, Celery, and Web Frontends)
	./start.sh

# ─────────────────────────────────────────────────────────────────────────────

# Backup & Restore
# ─────────────────────────────────────────────────────────────────────────────

backup: ## Create a timestamped database backup (→ ./backups/)
	@mkdir -p backups
	./scripts/backup.sh ./backups

restore: ## Restore from backup (usage: make restore BACKUP=./backups/file.sql.gz)
	@if [[ -z "$(BACKUP)" ]]; then \
		echo "Usage: make restore BACKUP=./backups/medical_rag_YYYYMMDD_HHMMSS.sql.gz"; \
		ls -lah backups/medical_rag_*.sql.gz 2>/dev/null || echo "No backups found in ./backups/"; \
		exit 1; \
	fi
	./scripts/restore.sh $(BACKUP)

# ─────────────────────────────────────────────────────────────────────────────
# Status & verification
# ─────────────────────────────────────────────────────────────────────────────

status: ## Check health of all services
	./scripts/healthcheck.sh prod

status-dev: ## Check health of dev services
	./scripts/healthcheck.sh dev

verify-week1: ## Run Week 1 verification script
	cd services/api && source .venv/bin/activate && \
	pip install asyncpg redis httpx -q && \
	python ../../scratch/week1_verify.py
