/**
 * @medical-rag/shared-types
 * Shared TypeScript types for API responses, used across admin and patient apps.
 * These mirror the Pydantic schemas in services/api/schemas/.
 */

// ── Health ────────────────────────────────────────────────────────────────────
export interface HealthResponse {
  status: "healthy" | "unhealthy";
  app: string;
  api_version: string;
  llm_provider: string;
  ollama_model?: string;
  embed_model?: string;
  storage_backend: string;
}

// ── Doctor ────────────────────────────────────────────────────────────────────
export interface Doctor {
  id: string;
  email: string;
  name: string;
  slug: string;
  portal_mode: "standalone" | "widget";
  disclaimer: string;
  confidence_threshold: number;
  llm_model: string;
  embedding_model: string;
  is_active: boolean;
  created_at: string;
}

// ── Document ──────────────────────────────────────────────────────────────────
export type DocumentStatus = "pending" | "processing" | "indexed" | "failed";
export type DocumentType = "textbook" | "research" | "guideline" | "notes";
export type TrustLevel = "primary" | "standard" | "supplementary";

export interface Document {
  id: string;
  doctor_id: string;
  filename: string;
  file_type: string;
  doc_type?: DocumentType;
  specialty?: string;
  publication_year?: number;
  trust_level: TrustLevel;
  status: DocumentStatus;
  error_message?: string;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

// ── Chat ──────────────────────────────────────────────────────────────────────
export interface SourceRef {
  document_title: string;
  page_number?: number;
  section_title?: string;
  relevance_score: number;
}

export interface ChatResponse {
  answer: string;
  sources: SourceRef[];
  disclaimer: string;
  confidence_score: number;
  cache_hit: boolean;
  messages_remaining: number | null;
}

export interface FreeLimitError {
  error: "FREE_LIMIT_REACHED";
  message: string;
  messages_remaining: 0;
}

// ── Review Queue ──────────────────────────────────────────────────────────────
export type ReviewStatus = "pending" | "answered" | "dismissed";

export interface ReviewQueueItem {
  id: string;
  doctor_id: string;
  original_query: string;
  agent_answer?: string;
  confidence_score?: number;
  curated_answer?: string;
  status: ReviewStatus;
  created_at: string;
  reviewed_at?: string;
}

// ── Audit Log ─────────────────────────────────────────────────────────────────
export interface AuditLog {
  id: string;
  doctor_id: string;
  patient_id?: string;
  session_id?: string;
  raw_query: string;
  rewritten_query?: string;
  answer?: string;
  confidence_score?: number;
  was_flagged: boolean;
  emergency_triggered: boolean;
  retry_count: number;
  latency_ms?: number;
  token_count?: number;
  created_at: string;
}
