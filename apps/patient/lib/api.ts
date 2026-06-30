/**
 * Patient Portal — Typed API Client
 * Wraps every backend endpoint consumed by the patient portal.
 */

const DOCTOR_ID = process.env.NEXT_PUBLIC_DOCTOR_ID ?? '00000000-0000-0000-0000-000000000001';

// ── Types ─────────────────────────────────────────────────────────────────────

export interface SourceChunk {
  chunk_id: string;
  filename: string;
  page_number?: number;
  section_title?: string;
  similarity: number;
  preview: string;
}

export interface ChatApiResponse {
  answer: string;
  query: string;
  sources: SourceChunk[];
  model: string;
  latency_ms: number;
  chunks_retrieved: number;
  had_context: boolean;
  doctor_id: string;
  confidence_score: number;
  confidence_level: 'high' | 'medium' | 'low' | 'unknown';
  flagged_for_review: boolean;
  emergency_detected: boolean;
  emergency_type: string;
  pii_found: boolean;
  anonymous: boolean;
  messages_remaining: number | null;
}

export interface MagicLinkResponse {
  message: string;
  magic_link: string;
}

export interface PatientInfo {
  patient_id: string;
  email: string;
  is_verified: boolean;
}

// ── Chat ──────────────────────────────────────────────────────────────────────

export async function sendChatMessage(
  query: string,
  sessionId?: string,
): Promise<ChatApiResponse> {
  const res = await fetch(`/api/v1/chat/${DOCTOR_ID}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',  // send cookies (patient_session, anon_session_id)
    body: JSON.stringify({ query, top_k: 5, session_id: sessionId }),
  });

  if (res.status === 403) {
    const data = await res.json().catch(() => ({}));
    if (data.detail === 'FREE_LIMIT_REACHED') {
      throw new FreeLimitError();
    }
  }

  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail ?? `Server error ${res.status}`);
  }

  return res.json();
}

// Custom error so UI can detect the limit-reached case
export class FreeLimitError extends Error {
  constructor() {
    super('FREE_LIMIT_REACHED');
    this.name = 'FreeLimitError';
  }
}

// ── Auth ──────────────────────────────────────────────────────────────────────

export async function requestMagicLink(email: string): Promise<MagicLinkResponse> {
  const res = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
    body: JSON.stringify({ email }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail ?? 'Could not send magic link.');
  }

  return res.json();
}

export async function verifyMagicToken(token: string): Promise<PatientInfo> {
  const res = await fetch(`/api/v1/auth/verify?token=${encodeURIComponent(token)}`, {
    credentials: 'include',
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail ?? 'Invalid or expired link.');
  }

  return res.json();
}

export async function getCurrentPatient(): Promise<PatientInfo | null> {
  const res = await fetch('/api/v1/auth/me', { credentials: 'include' });
  if (res.status === 401) return null;
  if (!res.ok) return null;
  return res.json();
}

export async function logout(): Promise<void> {
  await fetch('/api/v1/auth/logout', { method: 'POST', credentials: 'include' });
}
