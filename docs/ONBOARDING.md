# Medical RAG Platform — On-Premise Onboarding Guide

> **Target:** A doctor or IT administrator with basic Linux/terminal experience.  
> **Goal:** From zero to a running system in < 30 minutes.

---

## Prerequisites

| Requirement | Minimum Version | Check Command |
|---|---|---|
| Docker | 24.x | `docker --version` |
| Docker Compose | v2.20+ | `docker compose version` |
| Git | 2.x | `git --version` |
| `make` | any | `make --version` |
| Disk space | 20 GB free | `df -h` |
| RAM | 8 GB (16 GB recommended) | `free -h` |

> **Platform:** Linux (Ubuntu 22.04+ recommended) or macOS 13+.  
> Windows Subsystem for Linux (WSL2) is supported but not officially tested.

---

## Step 1 — Clone the repository

```bash
git clone https://github.com/your-org/medical-rag-platform.git
cd medical-rag-platform
```

---

## Step 2 — Configure environment

```bash
cp .env.example .env
```

Open `.env` and configure the required values:

```bash
nano .env   # or vim, code, etc.
```

### Required fields to change:

| Variable | What to set |
|---|---|
| `POSTGRES_PASSWORD` | Strong random password (e.g. `openssl rand -hex 16`) |
| `POSTGRES_APP_PASSWORD` | Different strong password for app user |
| `JWT_SECRET` | 32-byte random hex: `openssl rand -hex 32` |
| `ANON_SESSION_SECRET` | 32-byte random hex: `openssl rand -hex 32` |
| `DOMAIN` | Your public domain, e.g. `medichat.clinic.com` |
| `LLM_PROVIDER` | `openai` (recommended) or `local` (needs Ollama) |
| `OPENAI_API_KEY` | Your OpenAI API key (if using `openai` provider) |

### TLS Certificates

Before starting, you need TLS certificates. Options:

**Option A — Let's Encrypt (recommended for public servers):**
```bash
# Install certbot
apt install certbot -y

# Obtain certificate (port 80 must be accessible)
certbot certonly --standalone -d your-domain.com

# Update .env:
TLS_CERT_PATH=/etc/letsencrypt/live/your-domain.com/fullchain.pem
TLS_KEY_PATH=/etc/letsencrypt/live/your-domain.com/privkey.pem
```

**Option B — Self-signed (for internal/intranet use):**
```bash
mkdir -p certs
openssl req -x509 -nodes -days 3650 -newkey rsa:4096 \
  -keyout certs/server.key \
  -out certs/server.crt \
  -subj "/CN=your-domain.com"

# Update .env:
TLS_CERT_PATH=/path/to/certs/server.crt
TLS_KEY_PATH=/path/to/certs/server.key
```

---

## Step 3 — Start all services

```bash
make prod-up
```

This will:
1. Build Docker images for the API, patient portal, and admin portal
2. Start PostgreSQL, PgBouncer, 3× Redis instances, Nginx
3. All services start with `restart: unless-stopped`

**Expected output:**
```
Starting production stack...
[+] Building api... done
[+] Building patient... done
[+] Building admin... done
[+] Running 10/10
 ✔ Container medical_rag_postgres      Started
 ✔ Container medical_rag_pgbouncer     Started
 ✔ Container medical_rag_redis_auth    Started
 ✔ Container medical_rag_redis_cache   Started
 ✔ Container medical_rag_redis_celery  Started
 ✔ Container medical_rag_api           Started
 ✔ Container medical_rag_worker        Started
 ✔ Container medical_rag_patient       Started
 ✔ Container medical_rag_admin         Started
 ✔ Container medical_rag_nginx         Started
```

---

## Step 4 — Run database migrations

```bash
make migrate
```

This applies all Alembic schema migrations including:
- Core tables (doctors, patients, documents, chunks, review_queue, audit_logs)
- pgvector extension
- Full-text search GIN indexes (Week 15)
- Row-Level Security policies (Week 13)
- Cache version column (Week 15)

---

## Step 5 — Create your first doctor account

```bash
# Open a psql shell in the running Postgres container
make shell-db

# Or connect directly:
psql -h localhost -U medical_rag_user -d medical_rag
```

```sql
-- Create your doctor account
INSERT INTO doctors (id, email, name, specialty, created_at)
VALUES (
  gen_random_uuid(),
  'doctor@yourclinic.com',
  'Dr. Jane Smith',
  'General Practice',
  NOW()
);

-- Note the generated ID — you'll need it for the admin portal login
SELECT id, email, name FROM doctors ORDER BY created_at DESC LIMIT 1;
\q
```

---

## Step 6 — Access the portals

| Portal | URL | Who uses it |
|---|---|---|
| **Patient Portal** | `https://your-domain.com` | Patients — ask questions |
| **Admin/Doctor Portal** | `https://your-domain.com/admin` | Doctors — manage KB, review queue |
| **API Docs** | `https://your-domain.com/api/docs` | Developers — Swagger UI |
| **API Health** | `https://your-domain.com/health` | Monitoring systems |

---

## Step 7 — Upload your first document

1. Go to `https://your-domain.com/admin`
2. Sign in with your doctor account
3. Navigate to **Knowledge Base → Upload Document**
4. Upload a PDF, DOCX, or TXT medical document
5. The document will be processed in the background (1-5 minutes depending on size)
6. Status changes: `pending → processing → indexed`
7. Once `indexed`, patients can ask questions about it

---

## Ongoing Operations

### Check service health
```bash
make status
```

### View logs
```bash
make prod-logs          # All services
make prod-logs-api      # API only
make prod-logs-worker   # Celery worker only
```

### Create a backup
```bash
make backup
# Creates: ./backups/medical_rag_YYYYMMDD_HHMMSS.sql.gz
```

### Restore from backup
```bash
make restore BACKUP=./backups/medical_rag_20260714_020000.sql.gz
```

### Restart services (zero-downtime)
```bash
make prod-restart
```

### Update to a new version
```bash
git pull
make prod-up    # Rebuilds changed images
make migrate    # Apply new migrations
```

---

## Troubleshooting

### "Connection refused" on port 443
- Check Nginx is running: `docker ps | grep nginx`
- Verify TLS cert paths in `.env` exist inside the container
- Check Nginx logs: `docker logs medical_rag_nginx`

### API container won't start
- Check logs: `docker logs medical_rag_api`
- Verify all required `.env` variables are set
- Check PgBouncer is healthy: `docker inspect medical_rag_pgbouncer`

### Documents stuck in "processing" status
- Check the Celery worker: `make prod-logs-worker`
- Verify `CELERY_BROKER_URL` matches the `redis-celery` container
- Check `OPENAI_API_KEY` is valid (if using OpenAI for embeddings)

### "surprise logout" / auth issues
- Check `redis-auth` logs: `docker logs medical_rag_redis_auth`
- Verify `JWT_SECRET` and `ANON_SESSION_SECRET` didn't change between restarts
- `redis-auth` uses `noeviction` — tokens should never be evicted

### Patients getting stale answers
- The semantic cache is keyed with `cache_version` (auto-incremented on KB changes)
- Force cache bust: `UPDATE doctors SET cache_version = cache_version + 1 WHERE id = '...';`

---

## Architecture Overview

```
Internet
    │
    ▼
Nginx (443 TLS)
├── /api/* ─────────────────────────────────► FastAPI (8000)
│                                                  │
│   /api/*/stream (SSE, buffering off)              ├── PgBouncer ──► PostgreSQL 16
│                                                   ├── redis-auth (noeviction)
├── /admin/* ─────────────────────────────► Admin Next.js (3001)    ├── redis-cache (LRU)
│                                                   └── redis-celery ──► Celery Worker
└── / ──────────────────────────────────► Patient Next.js (3002)
```

---

## Security Checklist

Before going live with real patient data:

- [ ] `POSTGRES_PASSWORD` is a strong, unique password
- [ ] `JWT_SECRET` is at least 32 random bytes
- [ ] `ANON_SESSION_SECRET` is at least 32 random bytes
- [ ] TLS certificate is valid (not self-signed) for patient-facing systems
- [ ] `.env` is NOT committed to git (check `.gitignore`)
- [ ] Postgres port 5432 is NOT exposed externally (only PgBouncer connects)
- [ ] Redis ports are NOT exposed externally (only API/worker connects)
- [ ] Row-Level Security (RLS) migrations have been applied (`make migrate`)
- [ ] Firewall allows 80 and 443 only (not 8000, 3001, 3002, 5432, 6379)
- [ ] Auto-renewal is set up for Let's Encrypt certs (`certbot renew` in cron)

---

*Built with FastAPI, Next.js, PostgreSQL 16 + pgvector, LangGraph, and Redis.*
