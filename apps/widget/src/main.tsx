/**
 * Embeddable Medical Chat Widget — Web Component
 * ===============================================
 * Creates a <medical-chat> custom element that renders a floating chat bubble
 * with an iframe-less, shadow-DOM-isolated React chat widget.
 *
 * Attributes:
 *   doctor-id  — UUID of the doctor whose knowledge base to query
 *   api-base   — Base URL of the FastAPI backend (default: http://localhost:8000)
 *   theme      — 'light' (default) or 'dark'
 *
 * Usage:
 *   <script src="medical-chat.js"></script>
 *   <medical-chat doctor-id="..." api-base="https://api.example.com"></medical-chat>
 */
import React, { useEffect, useRef, useState, useCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { Bot, Send, X, Minimize2, MessageCircle, Phone, AlertTriangle } from 'lucide-react';

// ── CSS injected into shadow root ─────────────────────────────────────────────
const CSS = `
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&display=swap');
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  :host { display: block; font-family: 'Inter', sans-serif; }

  .fab {
    position: fixed;
    bottom: 24px; right: 24px;
    width: 56px; height: 56px;
    background: #f97316;
    border-radius: 50%;
    border: none;
    cursor: pointer;
    box-shadow: 0 4px 16px rgba(249,115,22,0.4);
    display: flex; align-items: center; justify-content: center;
    color: #fff;
    transition: transform 0.18s, box-shadow 0.18s;
    z-index: 9998;
  }
  .fab:hover { transform: translateY(-2px); box-shadow: 0 8px 24px rgba(249,115,22,0.5); }

  .chat-panel {
    position: fixed;
    bottom: 92px; right: 24px;
    width: 360px; height: 500px;
    background: #fff;
    border-radius: 16px;
    box-shadow: 0 16px 48px rgba(26,14,5,0.18);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    z-index: 9999;
    animation: popIn 0.22s ease;
  }

  @keyframes popIn {
    from { opacity: 0; transform: scale(0.92) translateY(12px); }
    to   { opacity: 1; transform: scale(1) translateY(0); }
  }

  .panel-header {
    background: linear-gradient(135deg, #f97316 0%, #ea6c0a 100%);
    padding: 1rem;
    display: flex; align-items: center; justify-content: space-between;
    flex-shrink: 0;
  }
  .panel-header-left { display: flex; align-items: center; gap: 0.5rem; color: #fff; }
  .panel-header-left h3 { font-size: 0.938rem; font-weight: 600; }
  .panel-header-left p  { font-size: 0.72rem; opacity: 0.85; }
  .panel-header-actions { display: flex; gap: 0.375rem; }
  .icon-btn {
    background: rgba(255,255,255,0.2);
    border: none; border-radius: 8px;
    width: 30px; height: 30px;
    display: flex; align-items: center; justify-content: center;
    color: #fff; cursor: pointer;
    transition: background 0.15s;
  }
  .icon-btn:hover { background: rgba(255,255,255,0.35); }

  .messages {
    flex: 1; overflow-y: auto;
    padding: 0.875rem;
    display: flex; flex-direction: column; gap: 0.625rem;
    background: #fdf8f0;
  }
  .messages::-webkit-scrollbar { width: 4px; }
  .messages::-webkit-scrollbar-thumb { background: #edd4a8; border-radius: 99px; }

  .welcome {
    text-align: center;
    padding: 1.5rem 0.5rem;
    color: #8b5e3c;
    font-size: 0.813rem;
  }
  .welcome h4 { color: #1a0e05; margin-bottom: 0.25rem; font-size: 0.938rem; }

  .msg-row { display: flex; flex-direction: column; }
  .msg-row.user { align-items: flex-end; }
  .msg-row.ai   { align-items: flex-start; }

  .bubble {
    max-width: 82%;
    padding: 0.6rem 0.875rem;
    border-radius: 12px;
    font-size: 0.838rem;
    line-height: 1.55;
  }
  .bubble.user { background: #f97316; color: #fff; border-bottom-right-radius: 4px; }
  .bubble.ai   {
    background: #fff;
    color: #1a0e05;
    border: 1px solid #f5e4c8;
    border-bottom-left-radius: 4px;
    box-shadow: 0 1px 3px rgba(26,14,5,0.06);
  }
  .badge {
    display: inline-block; margin-top: 4px;
    padding: 1px 6px; border-radius: 99px; font-size: 0.65rem; font-weight: 600;
  }
  .badge-high   { background: #dcfce7; color: #15803d; }
  .badge-medium { background: #fef3c7; color: #92400e; }
  .badge-low    { background: #fee2e2; color: #991b1b; }

  .typing { display: flex; gap: 4px; align-items: center; padding: 0.5rem 0.875rem; }
  .dot { width: 6px; height: 6px; background: #c4a882; border-radius: 50%;
    animation: blink 1.2s ease-in-out infinite; }
  .dot:nth-child(2) { animation-delay: 0.2s; }
  .dot:nth-child(3) { animation-delay: 0.4s; }
  @keyframes blink { 0%,80%,100% { opacity:0.3; transform:scale(0.8) } 40% { opacity:1; transform:scale(1) } }

  .emergency {
    background: #dc2626; color: #fff;
    padding: 0.4rem 0.75rem; font-size: 0.75rem;
    display: flex; align-items: center; gap: 0.4rem;
    animation: pulseRed 2.5s ease-in-out infinite;
    flex-shrink: 0;
  }
  @keyframes pulseRed { 0%,100% { background: #dc2626; } 50% { background: #b91c1c; } }

  .input-area {
    border-top: 1px solid #f5e4c8;
    background: #fff;
    padding: 0.625rem;
    display: flex; gap: 0.5rem; align-items: flex-end;
    flex-shrink: 0;
  }
  .input-area textarea {
    flex: 1; resize: none; border: 1.5px solid #edd4a8;
    border-radius: 8px; padding: 0.45rem 0.625rem;
    font-family: 'Inter', sans-serif; font-size: 0.838rem;
    background: #fdf8f0; color: #1a0e05;
    outline: none; max-height: 80px; min-height: 36px; line-height: 1.4;
    transition: border-color 0.15s;
  }
  .input-area textarea:focus { border-color: #f97316; }
  .send-btn {
    background: #f97316; color: #fff; border: none;
    border-radius: 8px; width: 36px; height: 36px;
    display: flex; align-items: center; justify-content: center;
    cursor: pointer; flex-shrink: 0; transition: background 0.15s;
  }
  .send-btn:hover:not(:disabled) { background: #ea6c0a; }
  .send-btn:disabled { opacity: 0.5; cursor: not-allowed; }

  .limit-notice {
    background: #fff0e0; border: 1px solid #fed7aa;
    border-radius: 8px; padding: 0.625rem 0.75rem;
    font-size: 0.75rem; color: #92400e; text-align: center;
    line-height: 1.4;
  }
  .limit-notice a {
    color: #f97316; font-weight: 600; text-decoration: none;
  }
  .limit-notice a:hover { text-decoration: underline; }

  .spinner {
    width: 14px; height: 14px;
    border: 2px solid rgba(255,255,255,0.4);
    border-top-color: #fff; border-radius: 50%;
    animation: spin 0.7s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  .powered-by {
    text-align: center; font-size: 0.65rem; color: #c4a882;
    padding: 4px 0 6px; background: #fdf8f0;
  }
`;

// ── Types ─────────────────────────────────────────────────────────────────────
interface Msg {
  id: string;
  role: 'user' | 'ai';
  content: string;
  confidence?: string;
  emergency?: boolean;
  // Week 14: streaming state
  streaming?: boolean;
  nodeLabel?: string;
}

// ── Widget React app ──────────────────────────────────────────────────────────
function Widget({ doctorId, apiBase }: { doctorId: string; apiBase: string }) {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [emergency, setEmergency] = useState(false);
  const [limitReached, setLimitReached] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  const streamAbortRef = useRef<AbortController | null>(null);

  const send = useCallback(async () => {
    const q = input.trim();
    if (!q || loading || limitReached) return;
    setInput('');
    if (taRef.current) taRef.current.style.height = 'auto';

    const userMsg: Msg = { id: crypto.randomUUID(), role: 'user', content: q };
    setMessages(prev => [...prev, userMsg]);
    setLoading(true);

    // Create AI bubble immediately
    const aiId = crypto.randomUUID();
    setMessages(prev => [...prev, {
      id: aiId, role: 'ai', content: '', streaming: true, nodeLabel: 'Connecting...',
    }]);

    streamAbortRef.current?.abort();

    const controller = new AbortController();
    streamAbortRef.current = controller;

    (async () => {
      let res: Response;
      try {
        res = await fetch(`${apiBase}/api/v1/chat/${doctorId}/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify({ query: q, top_k: 5 }),
          signal: controller.signal,
        });
      } catch (err) {
        if ((err as Error).name === 'AbortError') return;
        setMessages(prev => prev.map(m => m.id === aiId
          ? { ...m, content: 'Connection failed.', streaming: false, nodeLabel: undefined, confidence: 'low' }
          : m
        ));
        setLoading(false);
        return;
      }

      if (res.status === 403) {
        const d = await res.json().catch(() => ({}));
        if (d.detail === 'FREE_LIMIT_REACHED') {
          setLimitReached(true);
          setMessages(prev => prev.filter(m => m.id !== userMsg.id && m.id !== aiId));
          setInput(q);
          setLoading(false);
          return;
        }
      }

      if (!res.ok || !res.body) {
        setMessages(prev => prev.map(m => m.id === aiId
          ? { ...m, content: `Server error ${res.status}`, streaming: false, nodeLabel: undefined, confidence: 'low' }
          : m
        ));
        setLoading(false);
        return;
      }

      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = '';

      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const lines = buf.split('\n');
          buf = lines.pop() ?? '';
          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const raw = line.slice(6).trim();
            if (!raw || raw === '[DONE]') continue;
            try {
              const ev = JSON.parse(raw);
              if (ev.type === 'node') {
                setMessages(prev => prev.map(m => m.id === aiId ? { ...m, nodeLabel: ev.label } : m));
              } else if (ev.type === 'token') {
                setMessages(prev => prev.map(m => m.id === aiId
                  ? { ...m, content: m.content + ev.token, nodeLabel: undefined }
                  : m
                ));
              } else if (ev.type === 'done') {
                if (ev.emergency_detected) setEmergency(true);
                setMessages(prev => prev.map(m => m.id === aiId
                  ? {
                      ...m,
                      content: ev.answer || m.content,
                      streaming: false,
                      nodeLabel: undefined,
                      confidence: ev.confidence_level,
                      emergency: ev.emergency_detected,
                    }
                  : m
                ));
                setLoading(false);
              } else if (ev.type === 'error') {
                setMessages(prev => prev.map(m => m.id === aiId
                  ? { ...m, content: ev.message || 'Something went wrong.', streaming: false, nodeLabel: undefined, confidence: 'low' }
                  : m
                ));
                setLoading(false);
              }
            } catch { /* skip malformed */ }
          }
        }
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          setMessages(prev => prev.map(m => m.id === aiId
            ? { ...m, content: 'Stream interrupted.', streaming: false, nodeLabel: undefined, confidence: 'low' }
            : m
          ));
          setLoading(false);
        }
      }
    })();
  }, [input, loading, limitReached, doctorId, apiBase]);


  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  return (
    <>
      {/* FAB */}
      <button className="fab" onClick={() => setOpen(!open)} aria-label="Open medical chat">
        {open ? <X size={22} /> : <MessageCircle size={22} />}
      </button>

      {/* Panel */}
      {open && (
        <div className="chat-panel" role="dialog" aria-label="Medical chat">
          {/* Header */}
          <div className="panel-header">
            <div className="panel-header-left">
              <Bot size={20} />
              <div>
                <h3>MedChat</h3>
                <p>Powered by your doctor's knowledge base</p>
              </div>
            </div>
            <div className="panel-header-actions">
              <button className="icon-btn" onClick={() => setOpen(false)} title="Minimize">
                <Minimize2 size={14} />
              </button>
              <button className="icon-btn" onClick={() => setOpen(false)} title="Close">
                <X size={14} />
              </button>
            </div>
          </div>

          {/* Emergency */}
          {emergency && (
            <div className="emergency">
              <Phone size={12} />
              Emergency detected — call 911 or 988 immediately
            </div>
          )}

          {/* Messages */}
          <div className="messages">
            {messages.length === 0 && (
              <div className="welcome">
                <h4>👋 Hi there!</h4>
                <p>Ask me anything — I'll answer from your doctor's knowledge base.</p>
              </div>
            )}
            {messages.map(msg => (
              <div key={msg.id} className={`msg-row ${msg.role}`}>
                <div className={`bubble ${msg.role}`}>
                  {/* Node progress (pre-token phase) */}
                  {msg.role === 'ai' && msg.nodeLabel && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '0.72rem', opacity: 0.7 }}>
                      <span style={{ animation: 'spin 1s linear infinite', display: 'inline-block' }}>⟳</span>
                      {msg.nodeLabel}
                    </div>
                  )}
                  {/* Message content with optional streaming cursor */}
                  {msg.content && (
                    <span>
                      {msg.content}
                      {msg.streaming && <span style={{ opacity: 0.8, animation: 'blink 1s step-start infinite' }}>▌</span>}
                    </span>
                  )}
                  {/* Metadata (shown after streaming completes) */}
                  {msg.role === 'ai' && !msg.streaming && msg.confidence && (
                    <div>
                      <span className={`badge badge-${msg.confidence}`}>
                        {msg.confidence} confidence
                      </span>
                      {msg.emergency && (
                        <span className="badge" style={{ background: '#fee2e2', color: '#991b1b', marginLeft: 4 }}>
                          <AlertTriangle size={8} style={{ display: 'inline' }} /> Emergency
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {/* Fallback typing indicator (only when no streaming bubble) */}
            {loading && !messages.some(m => m.streaming) && (
              <div className="msg-row ai">
                <div className="bubble ai" style={{ padding: 0 }}>
                  <div className="typing">
                    <div className="dot" /><div className="dot" /><div className="dot" />
                  </div>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* Limit notice or Input */}
          {limitReached ? (
            <div style={{ padding: '0.625rem', background: '#fdf8f0', flexShrink: 0 }}>
              <div className="limit-notice">
                You've used all 3 free messages.{' '}
                <a href={`${apiBase.replace(':8000', ':3002')}/login`} target="_blank" rel="noreferrer">
                  Sign in for unlimited access →
                </a>
              </div>
            </div>
          ) : (
            <div className="input-area">
              <textarea
                ref={taRef}
                placeholder="Ask a question…"
                value={input}
                onChange={e => {
                  setInput(e.target.value);
                  e.target.style.height = 'auto';
                  e.target.style.height = `${Math.min(e.target.scrollHeight, 80)}px`;
                }}
                onKeyDown={onKey}
                disabled={loading}
                rows={1}
                aria-label="Your message"
              />
              <button className="send-btn" onClick={send} disabled={loading || !input.trim()} aria-label="Send">
                {loading ? <div className="spinner" /> : <Send size={14} />}
              </button>
            </div>
          )}

          <div className="powered-by">Powered by MedChat AI</div>
        </div>
      )}
    </>
  );
}

// ── Custom Element ────────────────────────────────────────────────────────────

class MedicalChatElement extends HTMLElement {
  private shadow: ShadowRoot;

  constructor() {
    super();
    this.shadow = this.attachShadow({ mode: 'open' });
  }

  connectedCallback() {
    const doctorId = this.getAttribute('doctor-id') ?? '00000000-0000-0000-0000-000000000001';
    const apiBase  = this.getAttribute('api-base')  ?? 'http://localhost:8000';

    // Inject CSS
    const style = document.createElement('style');
    style.textContent = CSS;
    this.shadow.appendChild(style);

    // Mount React into shadow root
    const mountPoint = document.createElement('div');
    this.shadow.appendChild(mountPoint);

    const root = createRoot(mountPoint);
    root.render(<Widget doctorId={doctorId} apiBase={apiBase} />);
  }
}

// Register custom element
if (!customElements.get('medical-chat')) {
  customElements.define('medical-chat', MedicalChatElement);
}
