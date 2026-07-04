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

// Week 14 — SSE streaming event types
export type SseEventType = 'start' | 'node' | 'token' | 'done' | 'error';

export interface SseStartEvent {
  type: 'start';
  trace_id: string;
  query: string;
}

export interface SseNodeEvent {
  type: 'node';
  node: string;
  label: string;
  seq: number;
}

export interface SseTokenEvent {
  type: 'token';
  token: string;
}

export interface SseDoneEvent {
  type: 'done';
  trace_id: string;
  answer: string;
  sources: SourceChunk[];
  model: string;
  grader_decision: string;
  retry_count: number;
  confidence_score: number;
  confidence_level: 'high' | 'medium' | 'low' | 'unknown';
  flagged_for_review: boolean;
  emergency_detected: boolean;
  emergency_type: string;
  pii_found: boolean;
  had_context: boolean;
  chunks_retrieved: number;
}

export interface SseErrorEvent {
  type: 'error';
  message: string;
  trace_id?: string;
}

export type SseEvent = SseStartEvent | SseNodeEvent | SseTokenEvent | SseDoneEvent | SseErrorEvent;

export interface MagicLinkResponse {
  message: string;
  magic_link: string;
}

export interface PatientInfo {
  patient_id: string;
  email: string;
  is_verified: boolean;
}

// ── Chat (blocking — backwards compatible) ────────────────────────────────────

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

// ── Chat (SSE streaming — Week 14) ───────────────────────────────────────────

/**
 * Stream a chat message via SSE.
 *
 * Calls onEvent() for each parsed SSE data frame:
 *   - 'start'  → query acknowledged, trace_id received
 *   - 'node'   → show node progress label ("Searching knowledge base...")
 *   - 'token'  → append token to message bubble
 *   - 'done'   → final answer + metadata (sources, confidence, etc.)
 *   - 'error'  → agent error
 *
 * The returned AbortController can be used to cancel streaming.
 */
export function streamChatMessage(
  query: string,
  onEvent: (event: SseEvent) => void,
  onError?: (err: Error) => void,
): AbortController {
  const controller = new AbortController();

  (async () => {
    let res: Response;
    try {
      res = await fetch(`/api/v1/chat/${DOCTOR_ID}/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ query, top_k: 5 }),
        signal: controller.signal,
      });
    } catch (err) {
      if ((err as Error).name === 'AbortError') return;
      onError?.(err instanceof Error ? err : new Error(String(err)));
      return;
    }

    if (res.status === 403) {
      const data = await res.json().catch(() => ({}));
      if (data.detail === 'FREE_LIMIT_REACHED') {
        onError?.(new FreeLimitError());
        return;
      }
    }

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      onError?.(new Error(err.detail ?? `Server error ${res.status}`));
      return;
    }

    if (!res.body) {
      onError?.(new Error('No response body'));
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });

        // SSE frames are newline-separated; data lines start with "data: "
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            const raw = line.slice(6).trim();
            if (!raw || raw === '[DONE]') continue;
            try {
              const event = JSON.parse(raw) as SseEvent;
              onEvent(event);
            } catch {
              // skip malformed frame
            }
          }
        }
      }
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        onError?.(err instanceof Error ? err : new Error(String(err)));
      }
    }
  })();

  return controller;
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
