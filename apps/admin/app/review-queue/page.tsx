'use client';
import { useEffect, useState } from 'react';
import {
  Clock,
  CheckCircle2,
  XCircle,
  ClipboardList,
  ChevronLeft,
  ChevronRight,
  X,
  Send,
  Inbox,
  BarChart3,
} from 'lucide-react';
import { Sidebar } from '@/components/Sidebar';
import { ToastContainer, showToast } from '@/components/Toast';
import { getReviewQueue, getReviewStats, resolveReviewItem, type ReviewItem, type ReviewStats } from '@/lib/api';

const PAGE_SIZE = 10;

const STATUS_CONFIG: Record<string, { cls: string; Icon: React.ElementType }> = {
  pending:   { cls: 'badge-yellow', Icon: Clock        },
  answered:  { cls: 'badge-green',  Icon: CheckCircle2 },
  dismissed: { cls: 'badge-muted',  Icon: XCircle      },
};

function StatusBadge({ status }: { status: string }) {
  const c = STATUS_CONFIG[status] ?? { cls: 'badge-muted', Icon: ClipboardList };
  return (
    <span className={`badge ${c.cls}`}>
      <c.Icon size={10} />
      {status}
    </span>
  );
}

function ConfidencePill({ score }: { score: number | null }) {
  if (score == null) return null;
  const pct = (score * 100).toFixed(0) + '%';
  const cls = score >= 0.75 ? 'badge-green' : score >= 0.5 ? 'badge-yellow' : 'badge-red';
  return <span className={`badge ${cls}`}>{pct}</span>;
}

export default function ReviewQueuePage() {
  const [items, setItems]         = useState<ReviewItem[]>([]);
  const [stats, setStats]         = useState<ReviewStats | null>(null);
  const [loading, setLoading]     = useState(true);
  const [offset, setOffset]       = useState(0);
  const [total, setTotal]         = useState(0);
  const [hasMore, setHasMore]     = useState(false);
  const [statusFilter, setFilter] = useState<string>('pending');
  const [activeItem, setActive]   = useState<ReviewItem | null>(null);
  const [curatedText, setCurated] = useState('');
  const [submitting, setSub]      = useState(false);

  const load = async (off = 0, sf = statusFilter) => {
    setLoading(true);
    try {
      const [qRes, sRes] = await Promise.all([
        getReviewQueue({ status: sf === 'all' ? undefined : sf, limit: PAGE_SIZE, offset: off }),
        getReviewStats(),
      ]);
      setItems(qRes.items); setTotal(qRes.total); setHasMore(qRes.has_more); setStats(sRes);
    } catch { /**/ }
    setLoading(false);
  };

  useEffect(() => { load(0, statusFilter); }, [statusFilter]);

  const openItem = (item: ReviewItem) => { setActive(item); setCurated(item.curated_answer ?? ''); };

  const submit = async (action: 'answer' | 'dismiss') => {
    if (!activeItem) return;
    if (action === 'answer' && !curatedText.trim()) {
      showToast('Please write a curated answer', 'error'); return;
    }
    setSub(true);
    try {
      await resolveReviewItem(activeItem.id, action, curatedText.trim() || undefined);
      showToast(action === 'answer' ? 'Answer saved' : 'Dismissed');
      setActive(null);
      await load(offset, statusFilter);
    } catch (e: any) {
      showToast(e.message ?? 'Failed to resolve', 'error');
    }
    setSub(false);
  };

  const STATS_CARDS = [
    { label: 'Pending',   value: stats?.pending,   Icon: Clock,        color: 'var(--yellow-bg)', iconColor: 'var(--yellow)' },
    { label: 'Answered',  value: stats?.answered,  Icon: CheckCircle2, color: 'var(--green-bg)',  iconColor: 'var(--green)'  },
    { label: 'Dismissed', value: stats?.dismissed, Icon: XCircle,      color: 'var(--red-bg)',    iconColor: 'var(--red)'    },
    { label: 'Total',     value: stats?.total,     Icon: BarChart3,    color: 'var(--blue-bg)',   iconColor: 'var(--blue)'   },
  ];

  const FILTERS = [
    { key: 'pending',   label: 'Pending'   },
    { key: 'answered',  label: 'Answered'  },
    { key: 'dismissed', label: 'Dismissed' },
    { key: 'all',       label: 'All'       },
  ];

  return (
    <div className="app-shell">
      <Sidebar pendingCount={stats?.pending} />

      <header className="header">
        <div>
          <div className="header-title">Review Queue</div>
          <div className="header-subtitle">
            {stats
              ? `${stats.pending} pending · ${stats.answered} answered · ${stats.dismissed} dismissed`
              : 'Loading…'}
          </div>
        </div>
      </header>

      <main className="main-content">
        {/* Stats */}
        {stats && (
          <div className="metrics-grid" style={{ marginBottom: '20px' }}>
            {STATS_CARDS.map(m => (
              <div className="metric-card" key={m.label}>
                <div className="metric-icon" style={{ background: m.color }}>
                  <m.Icon size={20} color={m.iconColor} strokeWidth={1.8} />
                </div>
                <div className="metric-value">{m.value ?? '—'}</div>
                <div className="metric-label">{m.label}</div>
              </div>
            ))}
          </div>
        )}

        {/* Filters */}
        <div style={{ display: 'flex', gap: '8px', marginBottom: '16px' }}>
          {FILTERS.map(f => (
            <button
              key={f.key}
              id={`rq-filter-${f.key}`}
              className={`btn btn-sm ${statusFilter === f.key ? 'btn-secondary' : 'btn-tertiary'}`}
              onClick={() => { setFilter(f.key); setOffset(0); }}
            >
              {f.label}
            </button>
          ))}
        </div>

        {/* Queue */}
        {loading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {[...Array(5)].map((_, i) => <div key={i} className="skeleton" style={{ height: '80px' }} />)}
          </div>
        ) : items.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-icon"><Inbox size={40} strokeWidth={1} opacity={0.4} /></div>
            <div className="empty-state-title">
              {statusFilter === 'pending' ? 'Inbox is clear!' : 'No items'}
            </div>
            <div className="empty-state-desc">
              {statusFilter === 'pending' ? 'All flagged queries have been reviewed' : 'No items with this status'}
            </div>
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
              {items.map(item => (
                <div
                  key={item.id}
                  id={`rq-item-${item.id.slice(0, 8)}`}
                  className="card"
                  style={{ cursor: 'pointer' }}
                  onClick={() => openItem(item)}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '12px' }}>
                    <div style={{ flex: 1 }}>
                      <div style={{ display: 'flex', gap: '8px', alignItems: 'center', marginBottom: '6px' }}>
                        <StatusBadge status={item.status} />
                        <ConfidencePill score={item.confidence_score} />
                        <span className="text-xs text-muted">{new Date(item.created_at).toLocaleDateString()}</span>
                      </div>
                      <p className="text-sm font-medium" style={{ color: 'var(--ink)', marginBottom: '4px' }}>
                        {item.original_query}
                      </p>
                      {item.agent_answer && (
                        <p className="text-xs text-muted truncate" title={item.agent_answer}>
                          AI: {item.agent_answer}
                        </p>
                      )}
                    </div>
                    {item.status === 'pending' && (
                      <button
                        id={`btn-review-${item.id.slice(0, 8)}`}
                        className="btn btn-primary btn-sm"
                        onClick={e => { e.stopPropagation(); openItem(item); }}
                        style={{ flexShrink: 0 }}
                      >
                        Review
                        <ChevronRight size={13} />
                      </button>
                    )}
                  </div>
                  {item.curated_answer && (
                    <div style={{
                      marginTop: '10px', padding: '10px 12px',
                      background: 'var(--green-bg)', borderRadius: 'var(--radius-sm)',
                      border: '1px solid var(--green-border)',
                    }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '4px' }}>
                        <CheckCircle2 size={12} color="var(--green)" />
                        <span className="text-xs font-medium" style={{ color: 'var(--green)' }}>Curated Answer</span>
                      </div>
                      <p className="text-sm" style={{ color: 'var(--body)' }}>{item.curated_answer}</p>
                    </div>
                  )}
                </div>
              ))}
            </div>

            {total > PAGE_SIZE && (
              <div className="pagination">
                <button className="page-btn" id="rq-prev" disabled={offset === 0}
                  onClick={() => { const n = Math.max(0, offset - PAGE_SIZE); setOffset(n); load(n, statusFilter); }}>
                  <ChevronLeft size={16} />
                </button>
                <span className="text-xs text-muted">{offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}</span>
                <button className="page-btn" id="rq-next" disabled={!hasMore}
                  onClick={() => { const n = offset + PAGE_SIZE; setOffset(n); load(n, statusFilter); }}>
                  <ChevronRight size={16} />
                </button>
              </div>
            )}
          </>
        )}
      </main>

      {/* Review Modal */}
      {activeItem && (
        <div className="modal-backdrop" onClick={() => setActive(null)}>
          <div className="modal" onClick={e => e.stopPropagation()}>
            <div className="modal-header">
              <div className="modal-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <ClipboardList size={18} />
                Review Query
              </div>
              <button className="modal-close" id="modal-close" onClick={() => setActive(null)}>
                <X size={18} />
              </button>
            </div>

            <div style={{ marginBottom: '16px' }}>
              <div className="form-label" style={{ marginBottom: '6px' }}>Patient Query</div>
              <div style={{
                padding: '12px 14px', background: 'var(--canvas-soft)',
                borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-soft)',
                fontSize: '0.9rem', color: 'var(--ink)',
              }}>
                {activeItem.original_query}
              </div>
            </div>

            {activeItem.agent_answer && (
              <div style={{ marginBottom: '16px' }}>
                <div className="form-label" style={{ marginBottom: '6px' }}>AI Answer</div>
                <div style={{
                  padding: '12px 14px', background: 'var(--canvas-soft)',
                  borderRadius: 'var(--radius-sm)', border: '1px solid var(--border-soft)',
                  fontSize: '0.875rem', color: 'var(--body-mid)',
                  maxHeight: '120px', overflowY: 'auto',
                }}>
                  {activeItem.agent_answer}
                </div>
              </div>
            )}

            <div className="form-group" style={{ marginBottom: '20px' }}>
              <label className="form-label" htmlFor="curated-answer-input">Your Curated Answer</label>
              <textarea
                id="curated-answer-input"
                className="input"
                rows={5}
                placeholder="Write the medically accurate answer here…"
                value={curatedText}
                onChange={e => setCurated(e.target.value)}
                disabled={activeItem.status !== 'pending' || submitting}
              />
              <div className="form-hint">This answer will be stored and used to improve future responses</div>
            </div>

            {activeItem.status === 'pending' ? (
              <div style={{ display: 'flex', gap: '10px', justifyContent: 'flex-end' }}>
                <button
                  id="btn-dismiss"
                  className="btn btn-tertiary"
                  onClick={() => submit('dismiss')}
                  disabled={submitting}
                >
                  <XCircle size={14} />
                  Dismiss
                </button>
                <button
                  id="btn-submit-answer"
                  className="btn btn-primary"
                  onClick={() => submit('answer')}
                  disabled={submitting || !curatedText.trim()}
                >
                  <Send size={14} />
                  {submitting ? 'Saving…' : 'Save Answer'}
                </button>
              </div>
            ) : (
              <div className="alert alert-info">
                <CheckCircle2 size={16} className="alert-icon" />
                This item is already <strong>{activeItem.status}</strong>.
              </div>
            )}
          </div>
        </div>
      )}

      <ToastContainer />
    </div>
  );
}
