'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  ChevronUp,
  FileText,
  Loader2,
  LogIn,
  LogOut,
  MessageSquare,
  Phone,
  Send,
  Shield,
  X,
  Zap,
} from 'lucide-react';
import {
  FreeLimitError,
  PatientInfo,
  SourceChunk,
  SseNodeEvent,
  SseDoneEvent,
  getCurrentPatient,
  logout,
  requestMagicLink,
  streamChatMessage,
} from '@/lib/api';

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

interface Message {
  id: string;
  role: 'user' | 'ai';
  content: string;
  timestamp: Date;
  // AI-only fields
  confidence_level?: 'high' | 'medium' | 'low' | 'unknown';
  confidence_score?: number;
  sources?: SourceChunk[];
  latency_ms?: number;
  emergency_detected?: boolean;
  emergency_type?: string;
  // Week 14: streaming state
  isStreaming?: boolean;
  nodeProgress?: string;  // current node label e.g. "Searching knowledge base..."
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

// Week 14: Node progress indicator shown while streaming
function NodeProgressBar({ label }: { label: string }) {
  return (
    <div style={{
      display: 'flex',
      alignItems: 'center',
      gap: '0.5rem',
      fontSize: '0.78rem',
      color: 'var(--coffee-500)',
      padding: '0.25rem 0',
    }}>
      <Loader2 size={13} style={{ animation: 'spin 1s linear infinite' }} />
      <span>{label}</span>
    </div>
  );
}

// Week 14: Streaming cursor (blinking pipe after last token)
function StreamCursor() {
  return (
    <span style={{
      display: 'inline-block',
      width: '2px',
      height: '1em',
      background: 'var(--orange-500)',
      marginLeft: '1px',
      verticalAlign: 'text-bottom',
      animation: 'blink 1s step-start infinite',
    }} />
  );
}

function EmergencyBanner({ type }: { type: string }) {
  return (
    <div className="emergency-banner" role="alert" aria-live="assertive">
      <Phone size={16} />
      <span>
        {type === 'suicidal'
          ? '🚨 If you\'re having thoughts of self-harm, please call 988 (Suicide & Crisis Lifeline) or 911 immediately.'
          : '🚨 Medical emergency detected. Call 911 immediately or visit your nearest ER.'}
      </span>
    </div>
  );
}

/**
 * ConfidenceBadge — shown to PATIENTS only.
 *
 * Week 17 (upgrade.md Issue 14):
 * Patients must NOT see the raw confidence float (e.g. "0.88").
 * A raw number implies false precision and causes over-trust or under-trust.
 * Qualitative labels ("High / Medium / Low confidence") are safer and
 * more actionable. The raw score is still stored in audit_logs for doctors.
 *
 * score prop is accepted for prop-compatibility but deliberately NOT rendered.
 */
function ConfidenceBadge({ level }: { level: string; score?: number }) {
  const labels: Record<string, string> = {
    high:    'High confidence',
    medium:  'Medium confidence',
    low:     'Low confidence',
    unknown: 'Confidence unknown',
  };
  const icons: Record<string, string> = {
    high: '●', medium: '◑', low: '○', unknown: '◌',
  };
  const tooltips: Record<string, string> = {
    high:    'This answer is well-supported by your doctor\'s knowledge base.',
    medium:  'This answer is partially supported. Your doctor may want to review it.',
    low:     'This answer has low support. Please consult your doctor directly.',
    unknown: 'Confidence could not be determined for this answer.',
  };

  const safeLevel = ['high', 'medium', 'low', 'unknown'].includes(level) ? level : 'unknown';

  return (
    <span
      className={`badge badge-${safeLevel}`}
      title={tooltips[safeLevel]}
      aria-label={`Answer confidence: ${labels[safeLevel]}`}
    >
      {icons[safeLevel]}&nbsp;{labels[safeLevel]}
    </span>
  );
}

function SourcesAccordion({ sources }: { sources: SourceChunk[] }) {
  const [open, setOpen] = useState(false);
  if (!sources.length) return null;
  return (
    <div style={{ marginTop: '0.5rem' }}>
      <button className="sources-toggle" onClick={() => setOpen(!open)}>
        <FileText size={12} />
        {sources.length} source{sources.length !== 1 ? 's' : ''}
        {open ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>
      {open && (
        <div className="sources-list">
          {sources.map((s) => (
            <div key={s.chunk_id} className="source-chip">
              <FileText size={10} />
              <strong>{s.filename}</strong>
              {s.page_number && ` · p.${s.page_number}`}
              {s.section_title && ` · ${s.section_title}`}
              <span style={{ color: 'var(--coffee-400)' }}>
                {Math.round(s.similarity * 100)}% match
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function TypingIndicator() {
  return (
    <div className="message-row ai">
      <div className="bubble ai" style={{ padding: 0, background: 'var(--bg-card)' }}>
        <div className="typing-dots">
          <span /><span /><span />
        </div>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Login Wall Modal
// ─────────────────────────────────────────────────────────────────────────────

function LoginWallModal({ onClose, onSuccess }: { onClose?: () => void; onSuccess: () => void }) {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [devLink, setDevLink] = useState('');
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email) return;
    setLoading(true);
    setError('');
    try {
      const res = await requestMagicLink(email);
      setDevLink(res.magic_link);
      setSent(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Something went wrong.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-box" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="modal-icon">
          <Shield size={24} />
        </div>

        {!sent ? (
          <>
            <h2 style={{ marginBottom: '0.375rem' }}>You\'ve reached your free limit</h2>
            <p style={{ marginBottom: '1.25rem' }}>
              Enter your email to get a magic link — no password needed. Unlimited questions after that.
            </p>

            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label htmlFor="modal-email">Email address</label>
                <input
                  id="modal-email"
                  className="input"
                  type="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoFocus
                />
              </div>
              {error && (
                <p style={{ color: 'var(--error-500)', fontSize: '0.813rem', marginBottom: '0.75rem' }}>
                  {error}
                </p>
              )}
              <button className="btn btn-primary btn-full" type="submit" disabled={loading}>
                {loading ? <span className="spinner" /> : <><LogIn size={15} /> Send Magic Link</>}
              </button>
            </form>
          </>
        ) : (
          <>
            <h2 style={{ marginBottom: '0.375rem' }}>Check your email ✓</h2>
            <p style={{ marginBottom: '1rem' }}>
              A magic link was sent to <strong>{email}</strong>. Click it to continue.
            </p>
            {devLink && (
              <div style={{
                background: 'var(--cream-100)',
                border: '1px solid var(--border-light)',
                borderRadius: 'var(--radius-md)',
                padding: '0.75rem',
                fontSize: '0.75rem',
                wordBreak: 'break-all',
                marginBottom: '1rem',
              }}>
                <p style={{ fontWeight: 600, color: 'var(--coffee-700)', marginBottom: '0.25rem' }}>
                  🛠 Dev mode — click directly:
                </p>
                <a href={devLink} style={{ color: 'var(--orange-500)' }}>{devLink}</a>
              </div>
            )}
            <button className="btn btn-ghost btn-full" onClick={onClose}>
              Close
            </button>
          </>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Main page
// ─────────────────────────────────────────────────────────────────────────────

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [patient, setPatient] = useState<PatientInfo | null>(null);
  const [showLoginWall, setShowLoginWall] = useState(false);
  const [showEmergency, setShowEmergency] = useState(false);
  const [emergencyType, setEmergencyType] = useState('');
  const [messagesRemaining, setMessagesRemaining] = useState<number | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  // Load current patient on mount
  useEffect(() => {
    getCurrentPatient().then(setPatient);
  }, []);

  // Auto-scroll
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  // Auto-resize textarea
  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = 'auto';
    e.target.style.height = `${Math.min(e.target.scrollHeight, 120)}px`;
  };

  const sendMessage = useCallback(async () => {
    const query = input.trim();
    if (!query || loading) return;

    const userMsg: Message = {
      id: crypto.randomUUID(),
      role: 'user',
      content: query,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
    setLoading(true);

    // Create the AI bubble immediately with streaming state
    const aiMsgId = crypto.randomUUID();
    const aiMsg: Message = {
      id: aiMsgId,
      role: 'ai',
      content: '',
      timestamp: new Date(),
      isStreaming: true,
      nodeProgress: 'Connecting...',
    };
    setMessages((prev) => [...prev, aiMsg]);

    // Cancel any previous stream
    streamAbortRef.current?.abort();

    const startTs = Date.now();

    streamAbortRef.current = streamChatMessage(
      query,
      (event) => {
        if (event.type === 'node') {
          // Update progress label
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiMsgId ? { ...m, nodeProgress: event.label } : m
            )
          );
        } else if (event.type === 'token') {
          // Append token to bubble content
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiMsgId
                ? { ...m, content: m.content + event.token, nodeProgress: undefined }
                : m
            )
          );
        } else if (event.type === 'done') {
          const done = event as SseDoneEvent;
          const latency = Date.now() - startTs;

          if (done.emergency_detected) {
            setEmergencyType(done.emergency_type);
            setShowEmergency(true);
          }

          // Finalize the bubble with all metadata
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiMsgId
                ? {
                    ...m,
                    content: done.answer || m.content,
                    isStreaming: false,
                    nodeProgress: undefined,
                    confidence_level: done.confidence_level,
                    confidence_score: done.confidence_score,
                    sources: done.sources,
                    latency_ms: latency,
                    emergency_detected: done.emergency_detected,
                    emergency_type: done.emergency_type,
                  }
                : m
            )
          );
          setLoading(false);
        } else if (event.type === 'error') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiMsgId
                ? {
                    ...m,
                    content: event.message || 'Something went wrong. Please try again.',
                    isStreaming: false,
                    nodeProgress: undefined,
                    confidence_level: 'low',
                  }
                : m
            )
          );
          setLoading(false);
        }
      },
      (err) => {
        if (err instanceof FreeLimitError) {
          setShowLoginWall(true);
          // Remove both the user message and the empty AI bubble
          setMessages((prev) => prev.filter((m) => m.id !== userMsg.id && m.id !== aiMsgId));
          setInput(query);
        } else {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === aiMsgId
                ? {
                    ...m,
                    content: err.message || 'Something went wrong. Please try again.',
                    isStreaming: false,
                    nodeProgress: undefined,
                    confidence_level: 'low',
                  }
                : m
            )
          );
        }
        setLoading(false);
      }
    );
  }, [input, loading]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const handleLogout = async () => {
    await logout();
    setPatient(null);
    setMessagesRemaining(3);
  };

  return (
    <div className="chat-root">
      {/* Emergency banner */}
      {showEmergency && <EmergencyBanner type={emergencyType} />}

      {/* Header */}
      <header className="chat-header">
        <a href="/" className="chat-header-logo" style={{ textDecoration: 'none' }}>
          <Bot size={20} color="var(--orange-500)" />
          MedChat
        </a>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          {/* Session info */}
          {patient ? (
            <>
              <span style={{ fontSize: '0.813rem', color: 'var(--text-secondary)' }}>
                {patient.email}
              </span>
              <button className="btn btn-ghost" onClick={handleLogout} style={{ padding: '0.4rem 0.75rem', fontSize: '0.813rem' }}>
                <LogOut size={14} /> Logout
              </button>
            </>
          ) : (
            <>
              {messagesRemaining !== null && (
                <div className="limit-pill">
                  <Zap size={11} />
                  {messagesRemaining} message{messagesRemaining !== 1 ? 's' : ''} left (free)
                </div>
              )}
              <button
                className="btn btn-primary"
                style={{ padding: '0.4rem 0.875rem', fontSize: '0.813rem' }}
                onClick={() => setShowLoginWall(true)}
              >
                <LogIn size={14} /> Sign in
              </button>
            </>
          )}
        </div>
      </header>

      {/* Messages */}
      <main className="chat-messages" id="chat-messages" aria-label="Chat messages">
        {messages.length === 0 && (
          <div style={{ textAlign: 'center', padding: '5rem 1rem', color: 'var(--text-muted)' }}>
            <MessageSquare size={40} style={{ margin: '0 auto 1.5rem', opacity: 0.4, color: 'var(--orange-500)' }} />
            <h3 style={{ fontFamily: 'Inter, system-ui, sans-serif', fontWeight: 600, color: 'var(--coffee-900)', fontSize: '1.5rem', marginBottom: '0.75rem' }}>
              Consult MedChat AI
            </h3>
            <p style={{ maxWidth: '420px', margin: '0 auto', fontSize: '0.938rem', color: 'var(--coffee-600)' }}>
              Ask any medical question. All answers are grounded in your doctor's verified clinical references and medical databases.
            </p>
            {!patient && (
              <p style={{ marginTop: '1rem', fontSize: '0.875rem', color: 'var(--orange-500)', fontWeight: 600 }}>
                You have 3 free questions remaining. Sign in for unlimited consultations.
              </p>
            )}
          </div>
        )}

        {messages.map((msg) => (
          <div key={msg.id} className={`message-row ${msg.role}`}>
            {msg.role === 'user' ? (
              <div className="bubble user">{msg.content}</div>
            ) : (
              <>
                <div className="bubble ai">
                  {/* Node progress indicator (streaming pre-token phase) */}
                  {msg.nodeProgress && (
                    <NodeProgressBar label={msg.nodeProgress} />
                  )}
                  {/* Streaming token content */}
                  {msg.content && (
                    <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65 }}>
                      {msg.content}
                      {msg.isStreaming && <StreamCursor />}
                    </div>
                  )}
                  {/* Sources (shown after streaming completes) */}
                  {!msg.isStreaming && msg.sources && msg.sources.length > 0 && (
                    <SourcesAccordion sources={msg.sources} />
                  )}
                </div>
                {/* Metadata row (only after streaming completes) */}
                {!msg.isStreaming && (
                  <div className="bubble-meta">
                    {msg.confidence_level && (
                      <ConfidenceBadge level={msg.confidence_level} score={msg.confidence_score} />
                    )}
                    {msg.latency_ms && (
                      <span>{msg.latency_ms}ms</span>
                    )}
                    {msg.emergency_detected && (
                      <span style={{ color: 'var(--error-500)', display: 'flex', alignItems: 'center', gap: '3px' }}>
                        <AlertTriangle size={11} /> Emergency
                      </span>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        ))}

        {/* Only show typing indicator when NOT in streaming mode (fallback) */}
        {loading && !messages.some(m => m.isStreaming) && <TypingIndicator />}
        <div ref={bottomRef} />
      </main>

      {/* Input bar */}
      <div className="chat-input-bar">
        <textarea
          ref={textareaRef}
          id="chat-input"
          placeholder="Ask a medical question…"
          value={input}
          onChange={handleInputChange}
          onKeyDown={handleKeyDown}
          disabled={loading}
          rows={1}
          aria-label="Your message"
        />
        <button
          id="send-btn"
          className="btn btn-primary"
          onClick={sendMessage}
          disabled={loading || !input.trim()}
          style={{ padding: '0.625rem 1rem', flexShrink: 0 }}
          aria-label="Send message"
        >
          {loading ? <span className="spinner" /> : <Send size={16} />}
        </button>
      </div>

      {/* Login wall modal */}
      {showLoginWall && (
        <LoginWallModal
          onClose={() => setShowLoginWall(false)}
          onSuccess={() => {
            setShowLoginWall(false);
            getCurrentPatient().then(setPatient);
          }}
        />
      )}
    </div>
  );
}
