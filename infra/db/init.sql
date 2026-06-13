-- ─────────────────────────────────────────────────────────────────────────────
-- Medical RAG Platform — Database Initialization Script
-- This runs automatically when the Postgres container first starts.
-- ─────────────────────────────────────────────────────────────────────────────

-- Enable pgvector extension (required for embedding storage & similarity search)
CREATE EXTENSION IF NOT EXISTS vector;

-- Enable UUID generation
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ── doctors ──────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS doctors (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email                 VARCHAR(255) UNIQUE NOT NULL,
  name                  VARCHAR(255) NOT NULL,
  slug                  VARCHAR(100) UNIQUE NOT NULL,
  password_hash         TEXT NOT NULL,
  portal_mode           VARCHAR(20) DEFAULT 'standalone',
  disclaimer            TEXT DEFAULT 'This AI is for informational purposes only and does not replace professional medical advice.',
  confidence_threshold  FLOAT DEFAULT 0.65,
  llm_model             VARCHAR(100) DEFAULT 'llama3.2:3b',
  embedding_model       VARCHAR(100) DEFAULT 'nomic-embed-text',
  max_retries           INT DEFAULT 3,
  is_active             BOOLEAN DEFAULT TRUE,
  features              JSONB DEFAULT '{}',
  created_at            TIMESTAMPTZ DEFAULT NOW(),
  updated_at            TIMESTAMPTZ DEFAULT NOW()
);

-- ── patients ─────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS patients (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) UNIQUE NOT NULL,
  password_hash TEXT,
  is_verified   BOOLEAN DEFAULT FALSE,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- ── documents ────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS documents (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id        UUID NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  filename         VARCHAR(500) NOT NULL,
  file_path        TEXT NOT NULL,
  file_type        VARCHAR(20) NOT NULL,
  doc_type         VARCHAR(50),
  specialty        VARCHAR(100),
  publication_year INT,
  trust_level      VARCHAR(20) DEFAULT 'standard',
  status           VARCHAR(20) DEFAULT 'pending',
  error_message    TEXT,
  chunk_count      INT DEFAULT 0,
  created_at       TIMESTAMPTZ DEFAULT NOW(),
  updated_at       TIMESTAMPTZ DEFAULT NOW()
);

-- ── chunks (vector store) ────────────────────────────────────────────────────
-- NOTE: embedding dimension is 768 for nomic-embed-text (Ollama local model).
-- Change to 1536 if switching to OpenAI text-embedding-3-small.
CREATE TABLE IF NOT EXISTS chunks (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id     UUID NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
  document_id   UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  content       TEXT NOT NULL,
  context       TEXT,
  embedding     VECTOR(768),
  chunk_index   INT NOT NULL,
  page_number   INT,
  section_title TEXT,
  metadata      JSONB DEFAULT '{}',
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- CRITICAL: All vector queries MUST filter by doctor_id to enforce tenant isolation
CREATE INDEX IF NOT EXISTS idx_chunks_doctor_id    ON chunks(doctor_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document_id  ON chunks(document_id);

-- HNSW index for fast approximate nearest-neighbour search (cosine distance)
-- m=16, ef_construction=64 is a good balance for this scale
CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON chunks
  USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

-- ── audit_logs ───────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS audit_logs (
  id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id            UUID NOT NULL REFERENCES doctors(id),
  patient_id           UUID REFERENCES patients(id),
  session_id           VARCHAR(255),
  raw_query            TEXT NOT NULL,
  rewritten_query      TEXT,
  retrieved_chunk_ids  UUID[],
  answer               TEXT,
  confidence_score     FLOAT,
  was_flagged          BOOLEAN DEFAULT FALSE,
  emergency_triggered  BOOLEAN DEFAULT FALSE,
  retry_count          INT DEFAULT 0,
  latency_ms           INT,
  token_count          INT,
  created_at           TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_doctor_id  ON audit_logs(doctor_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at DESC);

-- ── review_queue ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS review_queue (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doctor_id        UUID NOT NULL REFERENCES doctors(id),
  audit_log_id     UUID REFERENCES audit_logs(id),
  original_query   TEXT NOT NULL,
  agent_answer     TEXT,
  confidence_score FLOAT,
  curated_answer   TEXT,
  status           VARCHAR(20) DEFAULT 'pending',
  created_at       TIMESTAMPTZ DEFAULT NOW(),
  reviewed_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_review_queue_doctor_id ON review_queue(doctor_id);
CREATE INDEX IF NOT EXISTS idx_review_queue_status    ON review_queue(status);

-- ── super_admins ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS super_admins (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  created_at    TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Seed: Insert a default dev doctor for local testing (no auth needed in Week 1-2)
-- doctor_id: 00000000-0000-0000-0000-000000000001
-- Use X-Doctor-ID: 00000000-0000-0000-0000-000000000001 in API requests
-- ─────────────────────────────────────────────────────────────────────────────
INSERT INTO doctors (id, email, name, slug, password_hash)
VALUES (
  '00000000-0000-0000-0000-000000000001',
  'dev@example.com',
  'Dev Doctor',
  'dev-doctor',
  'not-a-real-hash-dev-only'
)
ON CONFLICT (id) DO NOTHING;
