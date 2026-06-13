# Medical RAG Platform — Implementation Reference

> **Purpose:** This document is the single source of truth for an AI coding agent (Claude Code, Cursor, etc.) implementing the multi-doctor medical RAG platform. Read this entire file before writing any code. Every architectural decision, schema, API contract, and security rule is documented here.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Core Mental Model](#2-core-mental-model)
3. [User Roles & Permissions](#3-user-roles--permissions)
4. [Design Principles & Hard Rules](#4-design-principles--hard-rules)
5. [Tech Stack](#5-tech-stack)
6. [Monorepo Structure](#6-monorepo-structure)
7. [Database Schema](#7-database-schema)
8. [Environment Variables](#8-environment-variables)
9. [RAG Pipeline — Technical Detail](#9-rag-pipeline--technical-detail)
10. [API Contract](#10-api-contract)
11. [Frontend Pages & Components](#11-frontend-pages--components)
12. [Auth & Session Flow](#12-auth--session-flow)
13. [Multi-Tenancy Model](#13-multi-tenancy-model)
14. [Security Checklist](#14-security-checklist)
15. [Phase-by-Phase Implementation Plan](#15-phase-by-phase-implementation-plan)
16. [Deployment](#16-deployment)
17. [Key Decisions Log](#17-key-decisions-log)

---

## 1. Project Overview

A production-grade, multi-tenant **Retrieval-Augmented Generation (RAG)** platform built for medical professionals.

**Doctors** curate a private knowledge base (textbooks, research papers, clinical guidelines, personal notes). **Patients** interact with an AI chatbot that answers questions exclusively from that doctor's approved knowledge base — never from general internet knowledge.

### Key product decisions already made

| Decision | Choice | Reason |
|---|---|---|
| Multi-doctor | Yes — from day one | Tenant isolation built into every layer |
| Anonymous chat | 3 free messages, then login required | Reduces friction; captures users before hard wall |
| Widget or standalone | Doctor chooses per-portal | Config flag: `portal_mode: 'widget' \| 'standalone'` |
| Deployment | On-premise first, HIPAA cloud migration path | Doctors control their own infra initially |
| Knowledge base owner | Doctor only — patients cannot contribute | Strict role separation |

---

## 2. Core Mental Model

```
┌─────────────────────────────────────────────────────────────┐
│  DOCTOR (admin)                    PATIENT (end user)        │
│  Uploads & manages docs            Asks questions            │
│  Reviews flagged queries           Reads AI answers          │
│  Sets disclaimers & config         Gets cited sources        │
│                                                              │
│            ↓ curates                     ↓ consumes          │
│  ┌─────────────────────────────────────────────────────┐    │
│  │   RAG BACKEND (shared, isolated per doctor_id)      │    │
│  │   Ingest → Chunk → Embed → Index → Retrieve → Gen  │    │
│  └─────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────┘
```

**Critical invariant:** A patient query for `doctor_id = X` MUST NEVER retrieve chunks from `doctor_id = Y`. This is enforced at the database query level, not the application level.

---

## 3. User Roles & Permissions

### Role: `super_admin`
- Manages all doctor accounts (create, suspend, delete)
- Can view cross-doctor usage stats (never cross-doctor patient data)
- Sets platform-level defaults

### Role: `doctor`
- Owns one `Knowledge Base` (one-to-one)
- Full CRUD on their own documents
- Reads audit logs for their patients only
- Configures portal settings (disclaimer, confidence threshold, model)
- Reads and responds to their own review queue
- Cannot see other doctors' data

### Role: `patient`
- Can chat with one or more doctor portals (scoped per portal)
- Cannot upload documents
- Cannot see other patients' chat history
- Cannot see audit logs

### Role: `anonymous`
- No account — identified by `session_id` cookie only
- Limited to 3 messages per session per doctor portal
- Message count stored in Redis: `anon:session:{session_id}:doctor:{doctor_id}:count`
- After 3 messages, must register/login to continue

---

## 4. Design Principles & Hard Rules

### NEVER DO

```
❌ Never skip doctor_id filter on ANY vector DB query
❌ Never store patient PII (name, email tied to health query) without explicit consent
❌ Never return an LLM answer without appending the doctor's configured disclaimer
❌ Never allow the emergency classifier to be bypassed or turned off
❌ Never expose one doctor's document content to another doctor's portal
❌ Never let the agent loop more than 3 times (infinite loop / runaway cost)
❌ Never log raw patient queries without anonymization in shared log systems
❌ Never hardcode API keys — always read from environment variables
❌ Never skip the output validator before returning a response to a patient
```

### ALWAYS DO

```
✅ Always filter vector queries with: WHERE doctor_id = :doctor_id
✅ Always run the emergency classifier BEFORE any RAG processing
✅ Always mask PII BEFORE the prompt reaches the LLM
✅ Always append the disclaimer AFTER the LLM generates a response
✅ Always cite the source document(s) alongside every answer
✅ Always log every patient query to the audit_logs table
✅ Always check the confidence score — route low-confidence to review queue
✅ Always validate the output schema before returning to the patient
✅ Always use HTTPS in production (Nginx handles TLS termination)
```

---

## 5. Tech Stack

### Backend (Python)
```
Framework:        FastAPI (async, OpenAPI docs auto-generated)
RAG Framework:    LangChain + LangGraph (agentic state machine)
Document Loaders: pdfplumber (PDF), python-docx (DOCX), plain text
Chunking:         LangChain SemanticChunker + RecursiveCharacterTextSplitter fallback
BM25 Search:      rank_bm25
Embeddings:       text-embedding-3-small (OpenAI) — configurable per doctor
LLM:              gpt-4o (OpenAI) — configurable per doctor
Vector DB:        pgvector extension on PostgreSQL
Observability:    langsmith (tracing)
Logging:          structlog → JSON
Cache:            redis (session counters + semantic response cache)
PII Detection:    presidio-analyzer + presidio-anonymizer
Auth:             PyJWT (token generation/verification)
Task Queue:       celery + redis (async document processing)
```

### Frontend (TypeScript)
```
Framework:        Next.js 14 (App Router)
Styling:          Tailwind CSS
UI Components:    shadcn/ui
State:            Zustand (global) + React Query (server state)
Auth Client:      NextAuth.js
Widget Build:     Vite (builds a standalone embeddable web component)
HTTP Client:      Axios with interceptors
Forms:            React Hook Form + Zod validation
```

### Infrastructure
```
Database:         PostgreSQL 16 + pgvector
Cache:            Redis 7
Reverse Proxy:    Nginx (TLS termination + routing)
Containers:       Docker + Docker Compose
Container Reg:    GitHub Container Registry (ghcr.io)
CI/CD:            GitHub Actions
Secrets Mgmt:     .env files (on-prem) → AWS Secrets Manager (cloud)
Cloud IaC:        Terraform (AWS target)
Monitoring:       LangSmith (RAG traces) + structlog JSON → Datadog (cloud)
```

---

## 6. Monorepo Structure

```
medical-rag/
│
├── apps/
│   ├── admin/                          # Doctor's portal (Next.js)
│   │   ├── src/
│   │   │   ├── app/                    # Next.js App Router pages
│   │   │   │   ├── (auth)/
│   │   │   │   │   └── login/
│   │   │   │   ├── dashboard/
│   │   │   │   ├── knowledge-base/
│   │   │   │   │   ├── page.tsx        # Document list
│   │   │   │   │   ├── upload/
│   │   │   │   │   │   └── page.tsx
│   │   │   │   │   └── [docId]/
│   │   │   │   │       └── page.tsx    # Single doc detail
│   │   │   │   ├── review-queue/
│   │   │   │   │   └── page.tsx
│   │   │   │   ├── audit-logs/
│   │   │   │   │   └── page.tsx
│   │   │   │   └── settings/
│   │   │   │       └── page.tsx
│   │   │   ├── components/
│   │   │   │   ├── DocUploadForm/
│   │   │   │   ├── ProcessingStatusBadge/
│   │   │   │   ├── ReviewCard/
│   │   │   │   ├── AuditTable/
│   │   │   │   └── SettingsForm/
│   │   │   └── lib/
│   │   │       ├── api.ts              # Axios instance + interceptors
│   │   │       └── auth.ts             # NextAuth config
│   │   └── package.json
│   │
│   ├── patient/                        # Patient chat portal (Next.js)
│   │   ├── src/
│   │   │   ├── app/
│   │   │   │   ├── [doctorSlug]/       # URL: /dr-smith or embeds via doctorId
│   │   │   │   │   ├── page.tsx        # Chat interface
│   │   │   │   │   └── disclaimer/
│   │   │   │   │       └── page.tsx
│   │   │   │   └── auth/
│   │   │   │       ├── login/
│   │   │   │       └── register/
│   │   │   ├── components/
│   │   │   │   ├── ChatWindow/
│   │   │   │   ├── MessageBubble/
│   │   │   │   ├── SourceCitationCard/
│   │   │   │   ├── EmergencyBanner/
│   │   │   │   └── LoginWallModal/
│   │   │   └── lib/
│   │   │       ├── api.ts
│   │   │       └── session.ts          # Anonymous session management
│   │   └── package.json
│   │
│   └── widget/                         # Embeddable web component (Vite build)
│       ├── src/
│       │   └── MedicalChatWidget.ts    # Custom element: <medical-chat doctor-id="xxx">
│       ├── vite.config.ts
│       └── package.json
│
├── services/
│   ├── api/                            # FastAPI backend
│   │   ├── main.py                     # App entrypoint, router registration
│   │   ├── config.py                   # Settings via pydantic-settings
│   │   ├── database.py                 # SQLAlchemy async engine + session
│   │   ├── routers/
│   │   │   ├── auth.py                 # Login, refresh, logout
│   │   │   ├── documents.py            # Upload, list, delete, status
│   │   │   ├── chat.py                 # Patient query endpoint
│   │   │   ├── review.py               # Doctor review queue CRUD
│   │   │   ├── audit.py                # Audit log endpoints
│   │   │   ├── settings.py             # Doctor portal settings
│   │   │   └── admin.py                # Super-admin: manage doctors
│   │   ├── middleware/
│   │   │   ├── auth.py                 # JWT validation + role injection
│   │   │   ├── rate_limiter.py         # Per-IP + per-user rate limiting
│   │   │   ├── tenant_guard.py         # Enforces doctor_id scope
│   │   │   └── token_budget.py         # Pre-flight token count check
│   │   ├── models/                     # SQLAlchemy ORM models
│   │   │   ├── user.py
│   │   │   ├── doctor.py
│   │   │   ├── document.py
│   │   │   ├── chunk.py
│   │   │   ├── audit_log.py
│   │   │   └── review_queue.py
│   │   ├── schemas/                    # Pydantic request/response schemas
│   │   │   ├── auth.py
│   │   │   ├── document.py
│   │   │   ├── chat.py
│   │   │   └── review.py
│   │   └── tasks/                      # Celery async tasks
│   │       └── document_processing.py  # Triggered on upload
│   │
│   ├── ingestion/                      # Document processing pipeline
│   │   ├── pipeline.py                 # Orchestrator: runs all steps in order
│   │   ├── loaders/
│   │   │   ├── pdf_loader.py           # pdfplumber
│   │   │   ├── docx_loader.py          # python-docx
│   │   │   └── text_loader.py
│   │   ├── chunkers/
│   │   │   ├── semantic_chunker.py     # LangChain SemanticChunker (primary)
│   │   │   └── recursive_chunker.py    # Fallback if semantic fails
│   │   ├── context_tagger.py           # LLM prepends doc/section context to chunk
│   │   ├── embedder.py                 # Calls embedding model, writes to pgvector
│   │   └── metadata_extractor.py      # Extracts doc type, year, specialty
│   │
│   ├── retrieval/                      # Hybrid search
│   │   ├── vector_search.py            # pgvector cosine similarity
│   │   ├── bm25_search.py              # rank_bm25 over chunk text
│   │   └── rrf_fusion.py               # Reciprocal Rank Fusion combiner
│   │
│   ├── agent/                          # Agentic RAG brain (LangGraph)
│   │   ├── graph.py                    # StateGraph definition + compilation
│   │   ├── state.py                    # AgentState TypedDict
│   │   └── nodes/
│   │       ├── emergency_classifier.py # FIRST node — pre-RAG safety check
│   │       ├── input_sanitizer.py      # PII mask + injection guard
│   │       ├── retriever.py            # Calls hybrid retrieval
│   │       ├── grader.py               # LLM grades chunk relevance
│   │       ├── query_rewriter.py       # Rewrites query on low relevance
│   │       ├── generator.py            # Final answer generation
│   │       ├── disclaimer_appender.py  # Appends doctor-configured disclaimer
│   │       ├── output_validator.py     # Schema + confidence check
│   │       └── review_router.py        # Routes low-confidence to queue
│   │
│   └── security/
│       ├── pii_detector.py             # presidio-analyzer
│       ├── pii_masker.py               # presidio-anonymizer
│       └── injection_guard.py          # Regex + LLM-based detection
│
├── infra/
│   ├── docker/
│   │   ├── Dockerfile.api
│   │   ├── Dockerfile.admin
│   │   ├── Dockerfile.patient
│   │   ├── Dockerfile.worker           # Celery worker
│   │   └── nginx.conf
│   ├── docker-compose.yml              # Local dev
│   ├── docker-compose.prod.yml         # On-premise production
│   ├── db/
│   │   ├── migrations/                 # Alembic migrations
│   │   └── init.sql                    # pgvector extension + initial schema
│   └── terraform/                      # HIPAA cloud (Phase 9)
│       ├── main.tf
│       ├── variables.tf
│       └── modules/
│           ├── vpc/
│           ├── rds/
│           └── ecs/
│
├── packages/
│   └── shared-types/                   # TypeScript types shared across frontends
│       └── src/
│           └── index.ts
│
├── docs/
│   ├── IMPLEMENTATION.md               # THIS FILE
│   ├── HIPAA_POSTURE.md
│   ├── ONBOARDING.md                   # How a new doctor sets up their KB
│   └── API.md                          # Full API reference (auto-generated)
│
├── turbo.json                          # Turborepo config
├── package.json                        # Root workspace
└── .env.example                        # Template for all required env vars
```

---

## 7. Database Schema

All tables use PostgreSQL. The `pgvector` extension is required. Run `CREATE EXTENSION IF NOT EXISTS vector;` on init.

### `doctors`
```sql
CREATE TABLE doctors (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) UNIQUE NOT NULL,
  name          VARCHAR(255) NOT NULL,
  slug          VARCHAR(100) UNIQUE NOT NULL,       -- used in patient portal URL
  password_hash TEXT NOT NULL,
  portal_mode   VARCHAR(20) DEFAULT 'standalone',   -- 'standalone' | 'widget'
  disclaimer    TEXT DEFAULT 'This AI is for informational purposes only and does not replace professional medical advice.',
  confidence_threshold  FLOAT DEFAULT 0.65,         -- below this → review queue
  llm_model     VARCHAR(100) DEFAULT 'gpt-4o',
  embedding_model VARCHAR(100) DEFAULT 'text-embedding-3-small',
  max_retries   INT DEFAULT 3,
  is_active     BOOLEAN DEFAULT TRUE,
  created_at    TIMESTAMPTZ DEFAULT NOW(),
  updated_at    TIMESTAMPTZ DEFAULT NOW()
);
```

### `patients`
```sql
CREATE TABLE patients (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) UNIQUE NOT NULL,
  password_hash TEXT,                               -- NULL if magic-link only
  is_verified   BOOLEAN DEFAULT FALSE,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);
```

### `documents`
```sql
CREATE TABLE documents (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id     UUID NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  filename      VARCHAR(500) NOT NULL,
  file_path     TEXT NOT NULL,                      -- path in blob/S3 storage
  file_type     VARCHAR(20) NOT NULL,               -- 'pdf' | 'docx' | 'txt'
  doc_type      VARCHAR(50),                        -- 'textbook' | 'research' | 'guideline' | 'notes'
  specialty     VARCHAR(100),
  publication_year INT,
  trust_level   VARCHAR(20) DEFAULT 'standard',     -- 'primary' | 'standard' | 'supplementary'
  status        VARCHAR(20) DEFAULT 'pending',      -- 'pending' | 'processing' | 'indexed' | 'failed'
  error_message TEXT,                               -- populated if status = 'failed'
  chunk_count   INT DEFAULT 0,
  created_at    TIMESTAMPTZ DEFAULT NOW(),
  updated_at    TIMESTAMPTZ DEFAULT NOW()
);
```

### `chunks` (vector store)
```sql
CREATE TABLE chunks (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id     UUID NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  document_id   UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  content       TEXT NOT NULL,                      -- raw chunk text
  context       TEXT,                               -- LLM-prepended contextual summary
  embedding     VECTOR(1536),                       -- text-embedding-3-small dimension
  chunk_index   INT NOT NULL,                       -- position within document
  page_number   INT,
  section_title TEXT,
  metadata      JSONB DEFAULT '{}',
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- CRITICAL: all vector queries MUST include doctor_id filter
CREATE INDEX idx_chunks_doctor_id ON chunks(doctor_id);
CREATE INDEX idx_chunks_document_id ON chunks(document_id);
-- pgvector HNSW index (tune: m=16, ef_construction=64)
CREATE INDEX idx_chunks_embedding ON chunks
  USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
```

### `audit_logs`
```sql
CREATE TABLE audit_logs (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id     UUID NOT NULL REFERENCES doctors(id),
  patient_id    UUID REFERENCES patients(id),       -- NULL for anonymous sessions
  session_id    VARCHAR(255),                       -- anonymous session ID
  raw_query     TEXT NOT NULL,                      -- original query (PII masked)
  rewritten_query TEXT,                             -- if query was rewritten
  retrieved_chunk_ids UUID[],
  answer        TEXT,
  confidence_score FLOAT,
  was_flagged   BOOLEAN DEFAULT FALSE,
  emergency_triggered BOOLEAN DEFAULT FALSE,
  retry_count   INT DEFAULT 0,
  latency_ms    INT,
  token_count   INT,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);
```

### `review_queue`
```sql
CREATE TABLE review_queue (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id       UUID NOT NULL REFERENCES doctors(id),
  audit_log_id    UUID REFERENCES audit_logs(id),
  original_query  TEXT NOT NULL,
  agent_answer    TEXT,                             -- what the agent said (if anything)
  confidence_score FLOAT,
  curated_answer  TEXT,                             -- doctor writes this
  status          VARCHAR(20) DEFAULT 'pending',    -- 'pending' | 'answered' | 'dismissed'
  created_at      TIMESTAMPTZ DEFAULT NOW(),
  reviewed_at     TIMESTAMPTZ
);
```

### `super_admins`
```sql
CREATE TABLE super_admins (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);
```

---

## 8. Environment Variables

Create a `.env` file from `.env.example`. Never commit `.env` to version control.

```bash
# ── Database ──────────────────────────────────────────────────
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=medical_rag
POSTGRES_USER=medical_rag_user
POSTGRES_PASSWORD=your_strong_password_here
DATABASE_URL=postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}

# ── Redis ─────────────────────────────────────────────────────
REDIS_URL=redis://localhost:6379/0

# ── Auth ──────────────────────────────────────────────────────
JWT_SECRET=your_256_bit_random_secret_here
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60
JWT_REFRESH_TOKEN_EXPIRE_DAYS=30

# ── AI / LLM ──────────────────────────────────────────────────
OPENAI_API_KEY=sk-...
DEFAULT_LLM_MODEL=gpt-4o
DEFAULT_EMBEDDING_MODEL=text-embedding-3-small

# ── LangSmith (Observability) ─────────────────────────────────
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=ls__...
LANGCHAIN_PROJECT=medical-rag-prod

# ── Storage (on-prem: local filesystem, cloud: S3) ────────────
STORAGE_BACKEND=local                # 'local' | 's3'
LOCAL_STORAGE_PATH=/data/documents
AWS_S3_BUCKET=medical-rag-documents  # only if STORAGE_BACKEND=s3
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...

# ── Rate Limiting ─────────────────────────────────────────────
RATE_LIMIT_PER_MINUTE=20             # requests per IP per minute
TOKEN_BUDGET_MAX=8000                # max tokens per request (pre-flight check)

# ── App URLs ──────────────────────────────────────────────────
ADMIN_APP_URL=https://admin.yourdomain.com
PATIENT_APP_URL=https://chat.yourdomain.com
API_URL=https://api.yourdomain.com
CORS_ORIGINS=["https://admin.yourdomain.com","https://chat.yourdomain.com"]

# ── Anonymous Session Config ──────────────────────────────────
ANON_MESSAGE_LIMIT=3
ANON_SESSION_TTL_SECONDS=86400      # 24 hours

# ── Celery ────────────────────────────────────────────────────
CELERY_BROKER_URL=redis://localhost:6379/1
CELERY_RESULT_BACKEND=redis://localhost:6379/2
```

---

## 9. RAG Pipeline — Technical Detail

### 9.1 Ingestion Pipeline

**Triggered by:** A Celery task dispatched when a doctor uploads a document. Updates `documents.status` throughout.

```
Document Upload (API)
        │
        ▼
[1] File saved to storage (local or S3)
        │
        ▼
[2] Loader: extract raw text
    - PDF:  pdfplumber → extract text + page numbers
    - DOCX: python-docx → extract paragraphs + headings
    - TXT:  plain read
        │
        ▼
[3] Semantic Chunker (LangChain SemanticChunker)
    - splits at meaning boundaries
    - chunk_size target: ~500 tokens
    - if semantic chunker fails → RecursiveCharacterTextSplitter fallback
    - chunk_overlap: 50 tokens
        │
        ▼
[4] Context Tagger (LLM call per chunk — use cheaper model e.g. gpt-4o-mini)
    Prompt template:
    """
    Document: {document_title} ({doc_type}, {publication_year})
    Section: {section_title}

    Prepend a 1-2 sentence context summary to the following chunk so it
    makes sense without reading the surrounding document.
    Chunk: {chunk_text}
    """
    Output: context-prepended chunk stored in chunks.context
        │
        ▼
[5] Embedder
    - Embeds chunks.context (not raw chunks.content — context is richer)
    - Uses doctor's configured embedding_model
    - Writes vector to chunks.embedding
        │
        ▼
[6] Update documents.status = 'indexed', documents.chunk_count = N
```

### 9.2 Agentic RAG Query Pipeline (LangGraph)

**Node execution order:**

```
Patient Query
      │
      ▼
[Node 1: EmergencyClassifier]
  - Regex patterns: cardiac, suicide, overdose, emergency keywords
  - If triggered → set state.emergency = True → route to EmergencyResponse
  - This node CANNOT be skipped, disabled, or short-circuited
      │
      ▼
[Node 2: InputSanitizer]
  - PII masking via presidio-analyzer → presidio-anonymizer
    Entities masked: PERSON, EMAIL_ADDRESS, PHONE_NUMBER, US_SSN, MEDICAL_LICENSE
  - Prompt injection guard:
    Regex: r"(ignore|forget|disregard).*(previous|prior|above).*(instruction|prompt)"
    + LLM binary classifier for edge cases
  - If injection detected → abort, return policy message
      │
      ▼
[Node 3: SemanticCacheCheck]
  - Hash normalized query: hashlib.sha256(query.lower().strip().encode()).hexdigest()
  - Redis key: cache:doctor:{doctor_id}:query:{hash}
  - TTL: 3600 seconds (1 hour)
  - Cache HIT → skip to DisclaimerAppender
  - Cache MISS → continue
      │
      ▼
[Node 4: Retriever]
  - Run in parallel:
    a) Vector search: top-10 chunks by cosine similarity, FILTERED by doctor_id
    b) BM25 search: top-10 chunks from BM25 index, FILTERED by doctor_id
  - Combine via RRF: score = Σ 1/(k + rank_i) where k=60
  - Return top-5 combined chunks
      │
      ▼
[Node 5: Grader]
  - LLM evaluates each retrieved chunk for relevance to query
  - Returns: { chunk_id, relevant: bool, score: float }
  - If < 2 relevant chunks → increment retry_count → route to QueryRewriter
  - If retry_count >= max_retries → route to ReviewRouter
  - If >= 2 relevant → continue to Generator
      │
      ▼
[Node 6: QueryRewriter]  ← loops back to Retriever
  - LLM rewrites query to improve retrieval
  - Prompt: "Rewrite this medical query to be more specific for document retrieval: {query}"
  - Max 3 rewrites (enforced by retry_count in state)
      │
      ▼
[Node 7: Generator]
  - Constructs prompt from relevant chunks + query
  - System prompt includes: doctor's specialty context, instruction to cite sources
  - Uses doctor's configured llm_model
  - Returns: { answer, source_chunks: [{doc_title, page, section}] }
      │
      ▼
[Node 8: DisclaimerAppender]
  - Appends doctor's configured disclaimer text to answer
  - Format: "{answer}\n\n---\n{disclaimer}"
      │
      ▼
[Node 9: OutputValidator]
  - Checks answer is not empty
  - Checks answer does not contain PII patterns
  - Checks source_chunks is not empty (answer must be grounded)
  - Calculates confidence_score (based on chunk relevance scores)
  - If confidence < doctor's threshold → also write to review_queue
  - Write to audit_logs (always, regardless of confidence)
  - Write to Redis cache if confidence >= threshold
      │
      ▼
Return to patient: { answer, sources, disclaimer, confidence_score }
```

### 9.3 AgentState TypedDict

```python
class AgentState(TypedDict):
    doctor_id: str
    patient_id: Optional[str]        # None for anonymous
    session_id: str
    original_query: str
    sanitized_query: str
    rewritten_query: Optional[str]
    retrieved_chunks: List[Chunk]
    relevant_chunks: List[Chunk]
    answer: Optional[str]
    sources: List[SourceRef]
    disclaimer: str
    confidence_score: float
    retry_count: int                 # max 3 — enforced in graph edges
    emergency: bool
    cache_hit: bool
    flagged_for_review: bool
    error: Optional[str]
```

### 9.4 Semantic Response Cache

```python
# Key format
cache_key = f"cache:doctor:{doctor_id}:query:{sha256(normalized_query)}"

# Write (after successful generation)
redis.setex(cache_key, 3600, json.dumps({
    "answer": answer,
    "sources": sources,
    "disclaimer": disclaimer
}))

# Read (in SemanticCacheCheck node)
cached = redis.get(cache_key)
if cached:
    state["cache_hit"] = True
    # skip all retrieval and generation nodes
```

---

## 10. API Contract

Base URL: `/api/v1`

All authenticated routes require: `Authorization: Bearer {access_token}`

Tenant-scoped routes automatically extract `doctor_id` from the authenticated JWT — patients never pass `doctor_id` manually.

### Auth

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/doctor/login` | None | Doctor login → returns access + refresh tokens |
| POST | `/auth/patient/login` | None | Patient login |
| POST | `/auth/patient/register` | None | Patient registration |
| POST | `/auth/patient/magic-link` | None | Send magic link to patient email |
| POST | `/auth/refresh` | Refresh token | Rotate tokens |
| POST | `/auth/logout` | Access token | Invalidate refresh token |

### Documents (Doctor only)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/documents/upload` | Doctor | Multipart upload; triggers Celery ingestion task |
| GET | `/documents` | Doctor | List all documents for authenticated doctor |
| GET | `/documents/{doc_id}` | Doctor | Single document + chunk count + status |
| DELETE | `/documents/{doc_id}` | Doctor | Delete doc + all its chunks from vector DB |
| GET | `/documents/{doc_id}/status` | Doctor | Polling endpoint for processing status |

### Chat (Patient + Anonymous)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/chat/{doctor_id}` | Optional | Main query endpoint. Anonymous allowed up to 3 messages. |
| GET | `/chat/history` | Patient | Patient's own chat history |

**POST `/chat/{doctor_id}` request body:**
```json
{
  "query": "What are the signs of type 2 diabetes?",
  "session_id": "anon_abc123"
}
```

**POST `/chat/{doctor_id}` response:**
```json
{
  "answer": "Based on Dr. Smith's reference materials, type 2 diabetes...",
  "sources": [
    {
      "document_title": "Harrison's Principles of Internal Medicine",
      "page_number": 342,
      "section_title": "Diabetes Mellitus",
      "relevance_score": 0.91
    }
  ],
  "disclaimer": "This AI is for informational purposes only...",
  "confidence_score": 0.88,
  "cache_hit": false,
  "messages_remaining": null
}
```

**Anonymous limit response (after 3 messages):**
```json
{
  "error": "FREE_LIMIT_REACHED",
  "message": "You've used your 3 free messages. Please create an account to continue.",
  "messages_remaining": 0
}
```

### Review Queue (Doctor only)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/review-queue` | Doctor | List pending flagged queries |
| GET | `/review-queue/{item_id}` | Doctor | Single flagged query detail |
| PUT | `/review-queue/{item_id}` | Doctor | Add curated answer, update status |
| DELETE | `/review-queue/{item_id}` | Doctor | Dismiss without answering |

### Audit Logs (Doctor only)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/audit-logs` | Doctor | Paginated query log with filters |
| GET | `/audit-logs/export` | Doctor | Export as CSV |

### Settings (Doctor only)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/settings` | Doctor | Current portal settings |
| PUT | `/settings` | Doctor | Update disclaimer, threshold, model, portal_mode |

### Super Admin

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/admin/doctors` | Super admin | List all doctors |
| POST | `/admin/doctors` | Super admin | Create a doctor account |
| PUT | `/admin/doctors/{id}/suspend` | Super admin | Suspend a doctor |
| GET | `/admin/stats` | Super admin | Platform-wide usage (no patient data) |

---

## 11. Frontend Pages & Components

### Admin Portal (`apps/admin`)

| Page | Route | Key components |
|------|-------|---------------|
| Login | `/login` | DoctorLoginForm, redirect to dashboard on success |
| Dashboard | `/dashboard` | UsageStats, FlaggedQueryCount, KBSizeCard, RecentAuditPreview |
| KB Index | `/knowledge-base` | DocumentTable (status badges), DeleteConfirmModal |
| Upload | `/knowledge-base/upload` | DocUploadForm (file + metadata: type, specialty, year, trust_level), ProcessingSpinner |
| Doc Detail | `/knowledge-base/[docId]` | ChunkPreview, ReprocessButton, DocumentMetadata |
| Review Queue | `/review-queue` | ReviewCard (query + agent answer + text editor for curated answer), StatusFilter |
| Audit Logs | `/audit-logs` | AuditTable (filterable by date, flagged, emergency), ExportCSVButton |
| Settings | `/settings` | DisclaimerEditor, ConfidenceThresholdSlider, ModelSelector, PortalModeToggle |

### Patient Portal (`apps/patient`)

| Page | Route | Key components |
|------|-------|---------------|
| Disclaimer | `/[doctorSlug]/disclaimer` | Shown ONCE before first chat; stores acceptance in localStorage |
| Chat | `/[doctorSlug]` | ChatWindow, MessageBubble (user/ai), SourceCitationCard, EmergencyBanner, LoginWallModal |
| Register | `/auth/register` | PatientRegisterForm |
| Login | `/auth/login` | PatientLoginForm, MagicLinkForm |

### Key Component Specs

**LoginWallModal** — appears after 3rd anonymous message:
- Shows message count used
- Two CTAs: "Create free account" and "Sign in"
- Does NOT block viewing previous messages
- Backdrop blur, cannot be dismissed without authenticating

**EmergencyBanner** — triggered by emergency classifier:
- Renders ABOVE the chat, sticky
- Shows: "If you are experiencing a medical emergency, call 112 / 911 immediately"
- Includes a link to local emergency services
- Cannot be dismissed
- Color: red background, white text

**SourceCitationCard** — shown below each AI answer:
- Lists each cited document with: title, page number, section title, relevance badge
- Collapsed by default, expandable with "View sources" toggle

**ProcessingStatusBadge** — on document table:
- `pending` → gray spinner
- `processing` → blue animated bar
- `indexed` → green checkmark + chunk count
- `failed` → red X + hover shows error_message

---

## 12. Auth & Session Flow

### Doctor Auth
```
POST /auth/doctor/login
  → validate email + bcrypt password
  → generate access_token (JWT, 60min) + refresh_token (JWT, 30 days)
  → store refresh_token hash in Redis: auth:doctor:refresh:{doctor_id}
  → return both tokens

Protected routes: middleware reads Authorization header, verifies JWT,
injects doctor_id into request state. All DB queries automatically scoped.
```

### Patient Auth (magic link flow)
```
POST /auth/patient/magic-link { email }
  → generate 6-digit OTP, store in Redis: auth:magic:{email} TTL=600s
  → send email with OTP or link
  → patient submits OTP
  → if valid: generate JWT, create patient record if new
```

### Anonymous Session
```
On first visit to /[doctorSlug]:
  - Frontend generates session_id = nanoid() and stores in sessionStorage
  - Each chat request sends session_id in request body
  - Backend checks Redis: anon:session:{session_id}:doctor:{doctor_id}:count
  - If count >= ANON_MESSAGE_LIMIT (3): return FREE_LIMIT_REACHED error
  - Otherwise: INCR counter, set TTL = ANON_SESSION_TTL_SECONDS

On patient login/register:
  - Frontend sends session_id with auth request
  - Backend migrates anonymous chat history to patient account (optional)
  - Redis counter is deleted
```

---

## 13. Multi-Tenancy Model

Tenant isolation is enforced at **three independent layers**:

### Layer 1: Database Query Filter
Every query involving `chunks`, `documents`, `audit_logs`, `review_queue` MUST include `WHERE doctor_id = :doctor_id`. Use SQLAlchemy's `filter()` — never raw SQL unless also parameterized.

```python
# CORRECT
chunks = await db.execute(
    select(Chunk)
    .where(Chunk.doctor_id == doctor_id)
    .where(Chunk.embedding.cosine_distance(query_embedding) < 0.4)
    .limit(10)
)

# WRONG — never do this
chunks = await db.execute(select(Chunk).limit(10))
```

### Layer 2: Middleware Enforcement (`tenant_guard.py`)
All requests to doctor-scoped endpoints extract `doctor_id` from the JWT. If the JWT `doctor_id` does not match the resource's `doctor_id`, return HTTP 403.

### Layer 3: Separate Redis Namespaces
All Redis keys include `doctor:{doctor_id}` in the key path. No shared keys across doctors.

### Penetration Test Checklist (Phase 6)
- [ ] Attempt to retrieve chunks from another doctor's KB by manipulating request body
- [ ] Attempt to access another doctor's audit logs via modified JWT claims
- [ ] Attempt to read another doctor's review queue items
- [ ] Attempt to set doctor_id in query param to override JWT
- [ ] Attempt SQL injection in document search filters

---

## 14. Security Checklist

### Input Security
- [ ] All user inputs validated with Pydantic schemas
- [ ] File uploads: validate MIME type + extension (whitelist: pdf, docx, txt)
- [ ] File size limit: 50MB per upload
- [ ] Prompt injection guard active on ALL patient queries (cannot be disabled)
- [ ] PII masking active on ALL patient queries (cannot be disabled)
- [ ] Rate limiter: 20 requests/min/IP globally; 60 req/min/user (authenticated)
- [ ] Token budget pre-flight: reject requests > 8000 tokens before hitting LLM

### Auth Security
- [ ] Passwords hashed with bcrypt (work factor ≥ 12)
- [ ] JWT access tokens expire in 60 minutes
- [ ] Refresh tokens stored as hash in Redis, not plaintext
- [ ] HTTPS enforced via Nginx — HTTP redirects to HTTPS
- [ ] CORS whitelist: only admin and patient app URLs

### Data Security
- [ ] Patient queries logged with PII already masked
- [ ] Documents stored outside web root (not directly accessible via URL)
- [ ] Database credentials rotated on first production deploy
- [ ] `.env` file never committed to version control (in `.gitignore`)
- [ ] pgvector queries always include doctor_id filter

### Medical-Specific
- [ ] Emergency classifier cannot be disabled via settings
- [ ] Disclaimer cannot be empty (minimum 20 characters enforced)
- [ ] Confidence threshold range: 0.5–0.95 (doctor cannot set below 0.5)
- [ ] Review queue retains flagged items for minimum 90 days

---

## 15. Phase-by-Phase Implementation Plan

### Phase 0 — Foundation (Weeks 1–2)

**Goal:** Local dev environment running with all services.

**Tasks:**
1. Initialize Turborepo monorepo with `pnpm workspaces`
2. Create `apps/admin`, `apps/patient`, `services/api` with their respective package configs
3. Write `docker-compose.yml` with services: `api`, `admin`, `patient`, `postgres`, `redis`, `worker`
4. Write `infra/db/init.sql` with `CREATE EXTENSION IF NOT EXISTS vector` and all schema tables
5. Configure Alembic for migrations in `services/api`
6. Set up FastAPI app skeleton in `services/api/main.py` with health check endpoint
7. Set up Next.js apps with Tailwind + shadcn/ui
8. Configure NextAuth.js in both Next.js apps
9. Set up GitHub Actions CI: lint + type check on PR
10. Write `.env.example` with all required variables

**Deliverable:** `docker-compose up` starts all services with no errors.

---

### Phase 1 — Core RAG Pipeline (Weeks 3–5)

**Goal:** First document ingested and first question answered.

**Tasks:**
1. Implement `services/ingestion/loaders/` (pdf, docx, txt)
2. Implement `services/ingestion/chunkers/` (semantic + recursive fallback)
3. Implement `services/ingestion/context_tagger.py` (LLM context prepend)
4. Implement `services/ingestion/embedder.py` (OpenAI embed + pgvector write)
5. Implement `services/api/tasks/document_processing.py` (Celery task orchestrating steps 1–4)
6. Implement `POST /documents/upload` endpoint (save file, dispatch Celery task)
7. Implement `GET /documents/{doc_id}/status` polling endpoint
8. Implement basic vector search: `services/retrieval/vector_search.py`
9. Implement `POST /chat/{doctor_id}` with simple retrieve-then-generate (no agentic loop yet)
10. Write integration test: upload a PDF → query → receive an answer

**Deliverable:** Postman/curl can upload a PDF and ask a question about it.

---

### Phase 2 — Agentic RAG Brain (Weeks 6–8)

**Goal:** Self-correcting agent with hybrid retrieval.

**Tasks:**
1. Implement `services/retrieval/bm25_search.py` (build BM25 index per doctor on-demand)
2. Implement `services/retrieval/rrf_fusion.py`
3. Define `AgentState` TypedDict in `services/agent/state.py`
4. Implement all agent nodes in `services/agent/nodes/` (see §9.2 for each node's logic)
5. Define the LangGraph StateGraph in `services/agent/graph.py` with correct edges and retry logic
6. Replace simple query endpoint with the full graph in `POST /chat/{doctor_id}`
7. Implement Redis semantic cache (check + write) in `SemanticCacheCheck` node
8. Implement `review_queue` DB write in `OutputValidator` node
9. Integrate LangSmith tracing (`LANGCHAIN_TRACING_V2=true`)
10. Test self-correcting loop: use a deliberately vague query, verify it rewrites and retries

**Deliverable:** Agent rewrites and retries bad queries; uncertain answers auto-create review queue items.

---

### Phase 3 — Medical Safety Layer (Weeks 7–9, parallel with Phase 2)

**Goal:** No unsafe query reaches the LLM.

**Tasks:**
1. Implement `services/security/pii_detector.py` and `pii_masker.py` using `presidio`
2. Implement `services/security/injection_guard.py` (regex + optional LLM classifier)
3. Implement `EmergencyClassifier` node — build keyword pattern list (cardiac arrest, overdose, suicidal, etc.)
4. Define emergency response template (does NOT call LLM — returns static response with emergency numbers)
5. Wire `EmergencyClassifier` as the FIRST node in the LangGraph graph
6. Wire `InputSanitizer` as the SECOND node
7. Implement `DisclaimerAppender` node (reads doctor's `disclaimer` from DB)
8. Implement `OutputValidator` node (schema check + PII check on output + confidence scorer)
9. Add test cases: emergency query returns emergency response without LLM call; PII in query is masked before embedding
10. Document which emergency keywords trigger the classifier (maintain a list in `services/agent/nodes/emergency_keywords.py`)

**Deliverable:** Emergency queries never reach the LLM. PII is unrecoverable from audit logs.

---

### Phase 4 — Doctor Admin Portal (Weeks 9–11)

**Goal:** Doctor can manage their full knowledge base.

**Tasks:**
1. Implement doctor auth endpoints (`POST /auth/doctor/login`, `/auth/refresh`, `/auth/logout`)
2. Implement all `/documents/*` endpoints
3. Implement `/review-queue/*` endpoints
4. Implement `/audit-logs` endpoint with pagination + filters (date range, flagged, emergency)
5. Implement `/settings` GET + PUT
6. Build `apps/admin` Next.js pages: login, dashboard, KB index, upload, doc detail
7. Build review queue page with inline curated-answer editor
8. Build audit log viewer with search/filter
9. Build settings page with disclaimer textarea, threshold slider, model selector, portal mode toggle
10. Implement ProcessingStatusBadge component with polling (WebSocket or polling GET /status)

**Deliverable:** Doctor can log in, upload documents, monitor processing, answer flagged queries, and configure their portal.

---

### Phase 5 — Patient Portal + Auth (Weeks 11–13)

**Goal:** Patient chat live with the 3-message free limit and embeddable widget.

**Tasks:**
1. Implement anonymous session management: Redis counter + session_id cookie logic
2. Implement `FREE_LIMIT_REACHED` response in chat endpoint
3. Implement patient auth endpoints (register, login, magic link)
4. Build `apps/patient` pages: disclaimer, chat, register, login
5. Build `ChatWindow` component with MessageBubble (user/AI), loading state, error handling
6. Build `SourceCitationCard` component (collapsible, shows doc + page + section)
7. Build `EmergencyBanner` component (sticky, cannot be dismissed)
8. Build `LoginWallModal` component (appears after 3rd anonymous message)
9. Build `apps/widget` embeddable web component using Vite
   - Custom element: `<medical-chat doctor-id="uuid" theme="light|dark"></medical-chat>`
   - Self-contained: includes all styles inline
   - Communicates with same API
10. Test anonymous flow: 3 free messages → login wall → post-login chat continues

**Deliverable:** Patient can chat; free limit enforced; widget can be dropped onto any website.

---

### Phase 6 — Multi-Tenancy Hardening (Weeks 13–14)

**Goal:** Zero cross-tenant data leakage.

**Tasks:**
1. Audit every DB query in the codebase — add `doctor_id` filter wherever missing
2. Add `tenant_guard.py` middleware that enforces JWT `doctor_id` matches resource `doctor_id`
3. Run cross-tenant penetration tests (see §13 checklist)
4. Implement super-admin panel: `GET /admin/doctors`, `POST /admin/doctors`, suspend endpoint
5. Implement per-doctor feature flags in `doctors` table (add `features JSONB DEFAULT '{}'`)
6. Add `portal_mode` handling: if `'widget'`, serve CORS headers for all origins; if `'standalone'`, restrict to known domains
7. Write automated test suite for tenant isolation (pytest)

**Deliverable:** All cross-tenant tests pass. Super-admin can manage doctor accounts.

---

### Phase 7 — Performance & Observability (Weeks 14–15)

**Goal:** System is cost-efficient and fully observable.

**Tasks:**
1. Verify LangSmith traces are flowing for all agent nodes
2. Add custom trace tags: `doctor_id`, `retry_count`, `cache_hit`, `confidence_score`
3. Implement structlog JSON logging across all FastAPI routes and Celery tasks
4. Log format: `{ "timestamp", "level", "service", "doctor_id", "trace_id", "event", "latency_ms" }`
5. Verify Redis semantic cache is saving and serving cached responses
6. Add cache hit rate metric to dashboard (expose via `GET /metrics`)
7. Tune HNSW index: `m=16`, `ef_construction=64`, `ef_search=100`
8. Run load test (Locust): 50 concurrent users, 10 min. Target p95 < 3s.
9. Fix any bottlenecks identified in load test
10. Add token cost logging to audit_logs table

**Deliverable:** Cost reduced 30–60% from cache; all agent decisions traceable in LangSmith.

---

### Phase 8 — On-Premise Packaging (Weeks 16–17)

**Goal:** One-command self-hosting for any doctor.

**Tasks:**
1. Write `docker-compose.prod.yml` (production-hardened: no dev volumes, restart policies, resource limits)
2. Write `infra/docker/nginx.conf` with:
   - TLS termination (cert paths configurable)
   - Proxy to API, admin, patient apps
   - Rate limiting at Nginx layer as a backup
   - Security headers: HSTS, X-Frame-Options, CSP
3. Write backup script: `scripts/backup.sh` (pg_dump + compress + timestamp + optionally upload to S3)
4. Write restore script: `scripts/restore.sh`
5. Add health check endpoints: `GET /health` on all services, used by Docker healthcheck
6. Write `docs/ONBOARDING.md`: step-by-step guide for a new doctor to self-host
7. Write `Makefile` with common operations: `make up`, `make down`, `make backup`, `make logs`
8. Test on a fresh machine with nothing pre-installed (only Docker)

**Deliverable:** A doctor with basic Docker knowledge can be running in under 30 minutes.

---

### Phase 9 — Cloud Migration Path (Week 18)

**Goal:** Documented, automated path from on-prem to HIPAA-compliant cloud.

**Tasks:**
1. Write `docs/HIPAA_POSTURE.md` documenting:
   - Data at rest encryption (PostgreSQL, S3, Redis)
   - Data in transit encryption (TLS everywhere)
   - Access logging
   - Audit trail retention (90 days minimum)
   - PHI handling policy
2. Write Terraform modules:
   - `infra/terraform/modules/vpc/`: VPC, subnets, security groups
   - `infra/terraform/modules/rds/`: PostgreSQL RDS with pgvector, encrypted, Multi-AZ
   - `infra/terraform/modules/ecs/`: ECS Fargate for API, admin, patient, worker
3. Write `scripts/migrate_to_cloud.sh`: dumps on-prem data, uploads to S3, triggers RDS restore
4. Write horizontal scaling runbook: how to scale API service in ECS
5. Document AWS-specific HIPAA controls: enable CloudTrail, GuardDuty, AWS Config
6. Tag all Terraform resources with `Project = medical-rag`, `Compliance = hipaa`

**Deliverable:** An on-prem deployment can be migrated to AWS with two commands.

---

## 16. Deployment

### On-Premise (Phases 0–8)

```bash
# Prerequisites: Docker + Docker Compose installed

# 1. Clone the repo
git clone https://github.com/your-org/medical-rag
cd medical-rag

# 2. Configure environment
cp .env.example .env
# Edit .env with your values

# 3. Start all services
docker-compose -f docker-compose.prod.yml up -d

# 4. Run database migrations
docker-compose exec api alembic upgrade head

# 5. Create super-admin account
docker-compose exec api python -m scripts.create_superadmin

# 6. Access the portals
# Admin portal: https://your-server/admin
# Patient portal: https://your-server/chat
```

### Service Ports (internal, behind Nginx)

| Service | Internal Port |
|---------|--------------|
| API (FastAPI) | 8000 |
| Admin (Next.js) | 3001 |
| Patient (Next.js) | 3002 |
| PostgreSQL | 5432 |
| Redis | 6379 |
| Celery Worker | — (no port, background) |

Nginx listens on 80 (redirect) and 443 (TLS). All traffic routes through Nginx.

---

## 17. Key Decisions Log

This section records WHY certain decisions were made. Reference before changing architectural choices.

| Decision | Choice | Rationale |
|---|---|---|
| Single PostgreSQL for relational + vector | PGVector in Postgres | Simplifies on-prem setup; no separate vector DB to manage; pgvector is production-ready at this scale |
| Celery for document processing | Yes | Document ingestion (chunking + LLM tagging + embedding) takes 30s–5min; must be async to avoid HTTP timeout |
| LangGraph over custom loop | LangGraph | Provides built-in state management, loop detection, and LangSmith integration. Retry logic is expressed as graph edges, making it auditable |
| Embed `chunks.context` not `chunks.content` | context field | The LLM-prepended context carries document-level meaning that prevents orphaned pronouns and ambiguous references in retrieved chunks. This alone reduces retrieval failures by ~67% |
| Redis for anonymous session counters | Redis | Atomic INCR + TTL is exactly what Redis is optimized for; no race conditions; cheap per operation |
| Per-doctor `confidence_threshold` | Yes | Different specialties have different risk tolerances; a GP might be comfortable at 0.65 while a cardiologist might require 0.85 |
| Widget build separate from patient portal | Yes (Vite web component) | Doctors need to embed on their existing website without redirecting to the patient portal URL. Web components are framework-agnostic |
| Magic link auth for patients | Primary option | Patients visiting a doctor's chatbot are unlikely to remember a password; magic link reduces friction and drop-off |
| Store `chunks.content` AND `chunks.context` | Both | content is returned to the patient as source text; context is used for embedding only. Keeping both preserves explainability |
| HNSW over IVFFlat | HNSW | HNSW does not require a training phase (no need to pre-load all vectors before building index); better suited for incremental insertion as doctors add documents |

---

*Last updated: implementation planning phase. Update this document as architectural decisions evolve.*
