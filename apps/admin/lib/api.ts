/**
 * API Client — typed wrappers around the FastAPI backend.
 * All requests go through Next.js rewrites: /api/* → http://localhost:8000/api/*
 */

const BASE = '/api/v1';
const DEV_DOCTOR_ID = '00000000-0000-0000-0000-000000000001';

async function fetchJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 
      'Content-Type': 'application/json', 
      'X-Doctor-ID': DEV_DOCTOR_ID,
      ...init?.headers 
    },
    ...init,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

// ── Types ────────────────────────────────────────────────────────────────────

export interface Settings {
  doctor_id: string;
  confidence_threshold: number;
  disclaimer: string;
  max_retries: number;
  llm_model: string;
  embedding_model: string;
  portal_mode: string;
  is_active: boolean;
  updated_at: string;
}

export interface Document {
  document_id: string;
  filename: string;
  status: string;
  chunk_count: number;
  doc_type: string | null;
  specialty: string | null;
  trust_level: string;
  file_type: string;
  created_at: string;
}

export interface DocumentList {
  documents: Document[];
  total: number;
}

export interface AuditLog {
  id: string;
  raw_query: string;
  rewritten_query: string | null;
  answer: string | null;
  confidence_score: number | null;
  was_flagged: boolean;
  emergency_triggered: boolean;
  retry_count: number;
  latency_ms: number | null;
  created_at: string;
}

export interface AuditLogList {
  logs: AuditLog[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
  flagged_count: number;
  emergency_count: number;
  avg_confidence: number | null;
  avg_latency_ms: number | null;
}

export interface ReviewItem {
  id: string;
  original_query: string;
  agent_answer: string | null;
  confidence_score: number | null;
  curated_answer: string | null;
  status: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface ReviewList {
  items: ReviewItem[];
  total: number;
  pending_count: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ReviewStats {
  pending: number;
  answered: number;
  dismissed: number;
  total: number;
}

// ── Settings API ─────────────────────────────────────────────────────────────

export const getSettings = () => fetchJSON<Settings>('/settings');

export const updateSettings = (data: Partial<Omit<Settings, 'doctor_id' | 'updated_at' | 'is_active' | 'embedding_model'>>) =>
  fetchJSON<{ updated: boolean; fields_changed: string[]; settings: Settings }>('/settings', {
    method: 'PUT',
    body: JSON.stringify(data),
  });

// ── Documents API ─────────────────────────────────────────────────────────────

export const getDocuments = () => fetchJSON<DocumentList>('/documents');

export const deleteDocument = (id: string) =>
  fetchJSON(`/documents/${id}`, { method: 'DELETE' });

export const uploadDocument = async (file: File, meta: {
  doc_type?: string;
  specialty?: string;
  trust_level?: string;
}) => {
  const form = new FormData();
  form.append('file', file);
  if (meta.doc_type) form.append('doc_type', meta.doc_type);
  if (meta.specialty) form.append('specialty', meta.specialty);
  form.append('trust_level', meta.trust_level ?? 'standard');
  const res = await fetch(`${BASE}/documents/upload`, { 
    method: 'POST', 
    headers: { 'X-Doctor-ID': DEV_DOCTOR_ID },
    body: form 
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
};

// ── Audit Logs API ────────────────────────────────────────────────────────────

export const getAuditLogs = (params?: {
  was_flagged?: boolean;
  emergency_triggered?: boolean;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}) => {
  const qs = new URLSearchParams();
  if (params?.was_flagged !== undefined) qs.set('was_flagged', String(params.was_flagged));
  if (params?.emergency_triggered !== undefined) qs.set('emergency_triggered', String(params.emergency_triggered));
  if (params?.date_from) qs.set('date_from', params.date_from);
  if (params?.date_to) qs.set('date_to', params.date_to);
  if (params?.limit) qs.set('limit', String(params.limit));
  if (params?.offset) qs.set('offset', String(params.offset));
  return fetchJSON<AuditLogList>(`/audit-logs?${qs}`);
};

// ── Review Queue API ──────────────────────────────────────────────────────────

export const getReviewStats = () => fetchJSON<ReviewStats>('/review-queue/stats');

export const getReviewQueue = (params?: {
  status?: string;
  limit?: number;
  offset?: number;
}) => {
  const qs = new URLSearchParams();
  if (params?.status) qs.set('status', params.status);
  if (params?.limit) qs.set('limit', String(params.limit));
  if (params?.offset) qs.set('offset', String(params.offset));
  return fetchJSON<ReviewList>(`/review-queue?${qs}`);
};

export const resolveReviewItem = (id: string, action: 'answer' | 'dismiss', curated_answer?: string) =>
  fetchJSON(`/review-queue/${id}`, {
    method: 'PUT',
    body: JSON.stringify({ action, curated_answer }),
  });
