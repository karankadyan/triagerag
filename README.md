# TriageRAG — Multi-Tenant Medical RAG Platform

A production-ready, multi-doctor **Medical Retrieval-Augmented Generation (RAG)** platform featuring grounded clinical Q&A, emergency triage safety guardrails, persistent hybrid search (pgvector + PostgreSQL FTS with RRF fusion), SSE streaming chat, human-in-the-loop review queues, and full multi-tenant isolation via PostgreSQL Row-Level Security (RLS).

---

## Key Features

- **Grounded Medical RAG Pipeline** — Persistent hybrid retrieval combining dense vector search (`pgvector`) and full-text search (PostgreSQL FTS) fused with Reciprocal Rank Fusion (`RRF`).
- **Agentic Safety & Triage Graph** — Modular pipeline (`services/agent/nodes/`) including:
  - `input_sanitizer_node` — Prompt/input sanitization
  - `safety_node` & `emergency_keywords` — Emergency triage classifier upgrade
  - `query_rewriter_node` — Clinical query optimization
  - `retriever_node` — Tenant-scoped hybrid retrieval
  - `grader_node` — Relevance grading
  - `generator_node` & `fallback_node` — Grounded answer generation or safe fallback
  - `output_validator_node` — Output verification
  - `disclaimer_appender_node` — Medical disclaimer enforcement
- **Real-Time SSE Streaming Chat** — Token-by-token streaming responses with live status updates in the patient portal.
- **Multi-Tenancy & RLS Hardening** — Strict doctor/tenant isolation enforced at the PostgreSQL Row-Level Security layer, plus dedicated super-admin endpoints.
- **Doctor Admin Portal** — Manage knowledge base documents, inspect the review queue, browse audit logs, and configure clinic settings.
- **Patient Portal & Embeddable Widget** — Branded landing page (`/`), gated chat experience (`/chat`) with login verification (`/login`, `/verify`), and a standalone embeddable chat widget (`apps/widget`).
- **Document Ingestion Pipeline** — Async Celery-backed loaders, chunkers, context tagger, and embedder (`services/ingestion/`).
- **Observability & Production Packaging** — Cost metering, audit logging with latency/trace IDs, PgBouncer, split Redis instances (`auth`, `cache`, `celery`), Nginx reverse proxy, and backup/restore scripts.

---

## Architecture & Repository Layout

```text
triagerag/
├── apps/
│   ├── patient/          # Next.js patient landing page (/), chat (/chat), login & verify (port 3002)
│   ├── admin/            # Next.js doctor admin portal: knowledge, review queue, audit logs, settings (port 3001)
│   └── widget/           # Vite embeddable floating chat widget & playground (port 5173)
├── services/
│   ├── api/              # FastAPI backend, Alembic migrations, SQLAlchemy models, routers, RAG modules
│   │   ├── models/       # doctor, patient, super_admin, document, chunk, review_queue, audit_log
│   │   ├── rag/          # retriever, fts_retriever, bm25_retriever, hybrid_retriever, rrf_fusion, prompt_builder, generator
│   │   └── routers/      # auth, doctor_auth, chat, documents, ingest, review_queue, audit_logs, settings, superadmin
│   ├── agent/            # Agentic graph, state, and safety/RAG nodes
│   └── ingestion/        # Document loaders, chunkers, context tagger, embedder, pipeline
├── packages/
│   └── shared-types/     # Shared TypeScript types across frontend apps
├── infra/                # Production Docker Compose, PgBouncer, Redis, DB init scripts
├── scripts/              # backup.sh, restore.sh, healthcheck.sh
├── docs/
│   └── ONBOARDING.md     # Detailed on-premise deployment guide
├── docker-compose.yml    # Local dev PostgreSQL 16 (pgvector) + Redis 7
├── start.sh              # Unified local dev bootloader (Docker, migrations, API, Celery, frontends)
└── Makefile              # Convenience commands for dev, prod, migrations, backups, and status
```

---

## Prerequisites

- **Docker** (24.x+) & **Docker Compose** (v2.20+)
- **Python 3** (for `services/api/.venv`)
- **Node.js** >= 20.0.0 & **pnpm** >= 9.0.0 (monorepo uses `pnpm@11.6.0` + Turborepo)
- **Ollama** (optional, if running with `LLM_PROVIDER=local`)

---

## Quick Start (Local Development)

### 1. Clone & configure environment

```bash
git clone https://github.com/karankadyan/triagerag.git
cd triagerag
cp .env.example .env
```

Edit `.env` with your database passwords, JWT/session secrets, and LLM provider settings (`openai` or `local`).

### 2. Launch the full stack with one command

```bash
make start
# or
./start.sh
```

`start.sh` automatically:
1. Creates `.env` from `.env.example` if missing.
2. Starts PostgreSQL 16 (`pgvector`) and Redis 7 via Docker Compose.
3. Sets up `services/api/.venv` and installs Python dependencies if needed.
4. Applies Alembic database migrations (`alembic upgrade head`).
5. Installs workspace Node dependencies with `pnpm`.
6. Launches the FastAPI server, Celery worker, and Turborepo frontend dev servers concurrently.

Press `Ctrl+C` to cleanly stop all processes and tear down the dev Docker containers.

### Local Service URLs

| Service | URL |
|---|---|
| **Patient Landing Page** | http://localhost:3002 |
| **Patient Chat Portal** | http://localhost:3002/chat |
| **Doctor Admin Portal** | http://localhost:3001 |
| **Widget Playground** | http://localhost:5173 |
| **FastAPI Swagger Docs** | http://localhost:8000/docs |

---

## Running Services Manually

```bash
# Start Postgres + Redis
make up

# Run Alembic migrations
make migrate

# Start FastAPI dev server (hot-reload)
make api

# Start Celery worker
make worker-dev

# Start frontend portals (Patient, Admin, Widget)
pnpm dev
```

See [run.txt](run.txt) for additional local development commands and Homebrew/Ollama instructions.

---

## Production / On-Premise Deployment

The full containerized production stack (`infra/docker-compose.prod.yml`) includes PostgreSQL, PgBouncer, 3× Redis instances (`auth`, `cache`, `celery`), FastAPI API, Celery worker, Patient portal, Admin portal, and Nginx with TLS.

```bash
make prod-up      # Build and start all production services
make migrate      # Apply Alembic migrations inside the API container
make status       # Check health of all services
make prod-logs    # Tail logs
make backup       # Create timestamped database backup in ./backups/
make prod-down    # Stop services while preserving volumes
```

For full step-by-step setup (including TLS certificates and required `.env` variables), see [docs/ONBOARDING.md](docs/ONBOARDING.md).

---

## Common Makefile Commands

Run `make help` to see all available targets:

- `make start` — Start the full local dev stack
- `make up` / `make down` — Start / stop dev Postgres & Redis containers
- `make api` — Run FastAPI dev server with reload
- `make worker-dev` — Run local Celery worker
- `make migrate` — Apply Alembic migrations (auto-detects dev or prod)
- `make backup` / `make restore BACKUP=...` — Backup or restore PostgreSQL
- `make status` / `make status-dev` — Run health checks
- `make prod-up` / `make prod-down` / `make prod-restart` — Manage production stack
