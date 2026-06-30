'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  ChevronDown,
  ChevronUp,
  FileText,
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
  ChatApiResponse,
  FreeLimitError,
  PatientInfo,
  SourceChunk,
  getCurrentPatient,
  logout,
  requestMagicLink,
  sendChatMessage,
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
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

function EmergencyBanner({ type }: { type: string }) {
  return (
    <div className="emergency-banner" role="alert" aria-live="assertive">
      <Phone size={16} />
      <span>
        {type === 'suicidal'
          ? '🚨 If you\'re having thoughts of self-harm, please call 988 (Suicide &amp; Crisis Lifeline) or 911 immediately.'
          : '🚨 Medical emergency detected. Call 911 immediately or visit your nearest ER.'}
      </span>
    </div>
  );
}

function ConfidenceBadge({ level, score }: { level: string; score?: number }) {
  return (
    <span className={`badge badge-${level}`}>
      {level === 'high' && '●'}
      {level === 'medium' && '◑'}
      {level === 'low' && '○'}
      {level.charAt(0).toUpperCase() + level.slice(1)} confidence
      {score !== undefined && ` · ${Math.round(score * 100)}%`}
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
            <h2 style={{ marginBottom: '0.375rem' }}>You've reached your free limit</h2>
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

    try {
      const response: ChatApiResponse = await sendChatMessage(query);

      if (response.emergency_detected) {
        setEmergencyType(response.emergency_type);
        setShowEmergency(true);
      }

      if (response.messages_remaining !== null && response.messages_remaining !== undefined) {
        setMessagesRemaining(response.messages_remaining);
      }

      const aiMsg: Message = {
        id: crypto.randomUUID(),
        role: 'ai',
        content: response.answer,
        timestamp: new Date(),
        confidence_level: response.confidence_level,
        confidence_score: response.confidence_score,
        sources: response.sources,
        latency_ms: response.latency_ms,
        emergency_detected: response.emergency_detected,
        emergency_type: response.emergency_type,
      };

      setMessages((prev) => [...prev, aiMsg]);
    } catch (err) {
      if (err instanceof FreeLimitError) {
        setShowLoginWall(true);
        // Remove the user message since we didn't get a response
        setMessages((prev) => prev.filter((m) => m.id !== userMsg.id));
        setInput(query);
      } else {
        const errMsg: Message = {
          id: crypto.randomUUID(),
          role: 'ai',
          content: err instanceof Error ? err.message : 'Something went wrong. Please try again.',
          timestamp: new Date(),
          confidence_level: 'low',
        };
        setMessages((prev) => [...prev, errMsg]);
      }
    } finally {
      setLoading(false);
    }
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
        <div className="chat-header-logo">
          <Bot size={20} color="var(--orange-500)" />
          MedChat
        </div>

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
          <div style={{ textAlign: 'center', padding: '3rem 1rem', color: 'var(--text-muted)' }}>
            <MessageSquare size={40} style={{ margin: '0 auto 1rem', opacity: 0.4 }} />
            <h3 style={{ fontFamily: 'DM Serif Display, serif', color: 'var(--coffee-800)', marginBottom: '0.5rem' }}>
              Ask your doctor's AI
            </h3>
            <p style={{ maxWidth: '360px', margin: '0 auto', fontSize: '0.875rem' }}>
              Ask any medical question. Answers are grounded in your doctor's verified knowledge base.
            </p>
            {!patient && (
              <p style={{ marginTop: '0.75rem', fontSize: '0.813rem', color: 'var(--orange-500)', fontWeight: 500 }}>
                3 free questions — sign in for unlimited access.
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
                  <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65 }}>{msg.content}</div>
                  {msg.sources && msg.sources.length > 0 && (
                    <SourcesAccordion sources={msg.sources} />
                  )}
                </div>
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
              </>
            )}
          </div>
        ))}

        {loading && <TypingIndicator />}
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
