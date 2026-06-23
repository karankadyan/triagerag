'use client';
import { useEffect, useState } from 'react';
import {
  MessageSquare,
  AlertTriangle,
  Siren,
  BarChart3,
  Clock,
  ChevronLeft,
  ChevronRight,
  CheckCircle2,
  ClipboardList,
} from 'lucide-react';
import { Sidebar } from '@/components/Sidebar';
import { ToastContainer } from '@/components/Toast';
import { getAuditLogs, type AuditLog, type AuditLogList } from '@/lib/api';

const PAGE_SIZE = 15;

function ConfidencePill({ score }: { score: number | null }) {
  if (score == null) return <span className="text-muted text-xs">—</span>;
  const pct = (score * 100).toFixed(0) + '%';
  const cls = score >= 0.75 ? 'badge-green' : score >= 0.5 ? 'badge-yellow' : 'badge-red';
  return <span className={`badge ${cls}`}>{pct}</span>;
}

export default function AuditLogsPage() {
  const [data, setData]         = useState<AuditLogList | null>(null);
  const [loading, setLoading]   = useState(true);
  const [offset, setOffset]     = useState(0);
  const [filter, setFilter]     = useState<'all' | 'flagged' | 'emergency'>('all');
  const [expanded, setExpanded] = useState<string | null>(null);

  const load = async (off = offset, f = filter) => {
    setLoading(true);
    try {
      const params: Parameters<typeof getAuditLogs>[0] = { limit: PAGE_SIZE, offset: off };
      if (f === 'flagged')   params.was_flagged = true;
      if (f === 'emergency') params.emergency_triggered = true;
      setData(await getAuditLogs(params));
    } catch { /**/ }
    setLoading(false);
  };

  useEffect(() => { load(0, filter); }, [filter]);

  const changePage = (newOffset: number) => { setOffset(newOffset); load(newOffset, filter); };
  const totalPages = data ? Math.ceil(data.total / PAGE_SIZE) : 0;
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;

  const STATS = [
    { label: 'Total Queries',  value: data?.total,           Icon: MessageSquare, color: 'var(--blue-bg)',   iconColor: 'var(--blue)'   },
    { label: 'Flagged',        value: data?.flagged_count,   Icon: AlertTriangle, color: 'var(--yellow-bg)', iconColor: 'var(--yellow)' },
    { label: 'Emergencies',    value: data?.emergency_count, Icon: Siren,         color: 'var(--red-bg)',    iconColor: 'var(--red)'    },
    { label: 'Avg Confidence', value: data?.avg_confidence != null ? `${(data.avg_confidence*100).toFixed(0)}%` : '—',
      Icon: BarChart3, color: 'var(--green-bg)', iconColor: 'var(--green)' },
  ];

  const FILTERS = [
    { key: 'all' as const,       label: 'All',         Icon: ClipboardList  },
    { key: 'flagged' as const,   label: 'Flagged',     Icon: AlertTriangle  },
    { key: 'emergency' as const, label: 'Emergencies', Icon: Siren          },
  ];

  return (
    <div className="app-shell">
      <Sidebar />

      <header className="header">
        <div>
          <div className="header-title">Audit Logs</div>
          <div className="header-subtitle">
            {data
              ? `${data.total.toLocaleString()} queries · ${data.flagged_count} flagged · ${data.emergency_count} emergencies`
              : 'Loading…'}
          </div>
        </div>
        {data && (
          <div className="header-actions" style={{ gap: '16px' }}>
            {data.avg_confidence != null && (
              <span className="text-xs text-muted">
                Avg confidence: <strong>{(data.avg_confidence * 100).toFixed(0)}%</strong>
              </span>
            )}
            {data.avg_latency_ms != null && (
              <span className="text-xs text-muted">
                Avg latency: <strong>{(data.avg_latency_ms / 1000).toFixed(1)}s</strong>
              </span>
            )}
          </div>
        )}
      </header>

      <main className="main-content">
        {/* Stats */}
        {data && (
          <div className="metrics-grid" style={{ marginBottom: '20px' }}>
            {STATS.map(m => (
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
              id={`audit-filter-${f.key}`}
              className={`btn btn-sm ${filter === f.key ? 'btn-secondary' : 'btn-tertiary'}`}
              onClick={() => { setFilter(f.key); setOffset(0); }}
            >
              <f.Icon size={13} />
              {f.label}
            </button>
          ))}
        </div>

        {/* Table */}
        {loading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {[...Array(6)].map((_, i) => <div key={i} className="skeleton" style={{ height: '60px' }} />)}
          </div>
        ) : !data?.logs.length ? (
          <div className="empty-state">
            <div className="empty-state-icon"><ClipboardList size={40} strokeWidth={1} opacity={0.4} /></div>
            <div className="empty-state-title">No audit logs yet</div>
            <div className="empty-state-desc">Patient queries will be logged here automatically</div>
          </div>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Query</th>
                    <th>Confidence</th>
                    <th>Retries</th>
                    <th>Latency</th>
                    <th>Flags</th>
                    <th>Time</th>
                  </tr>
                </thead>
                <tbody>
                  {data.logs.map(log => (
                    <>
                      <tr
                        key={log.id}
                        style={{ cursor: 'pointer' }}
                        onClick={() => setExpanded(expanded === log.id ? null : log.id)}
                      >
                        <td style={{ maxWidth: '320px' }}>
                          <div className="truncate text-sm font-medium" style={{ color: 'var(--ink)' }}
                            title={log.raw_query}>
                            {log.raw_query}
                          </div>
                          {log.rewritten_query && (
                            <div className="truncate text-xs text-muted" title={log.rewritten_query}>
                              ↪ {log.rewritten_query}
                            </div>
                          )}
                        </td>
                        <td><ConfidencePill score={log.confidence_score} /></td>
                        <td><span className="text-xs text-muted">{log.retry_count}</span></td>
                        <td>
                          {log.latency_ms
                            ? <span className="text-xs font-mono">{(log.latency_ms / 1000).toFixed(1)}s</span>
                            : <span className="text-xs text-muted">—</span>}
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: '4px', alignItems: 'center' }}>
                            {log.emergency_triggered && (
                              <span className="badge badge-red"><Siren size={9} /></span>
                            )}
                            {log.was_flagged && (
                              <span className="badge badge-yellow"><AlertTriangle size={9} /></span>
                            )}
                            {!log.emergency_triggered && !log.was_flagged && (
                              <CheckCircle2 size={14} color="var(--green)" strokeWidth={2} />
                            )}
                          </div>
                        </td>
                        <td className="text-xs text-muted">
                          {new Date(log.created_at).toLocaleString()}
                        </td>
                      </tr>
                      {expanded === log.id && (
                        <tr key={`${log.id}-expanded`}>
                          <td colSpan={6} style={{ padding: '0 16px 16px' }}>
                            <div style={{
                              background: 'var(--canvas-soft)',
                              border: '1px solid var(--border-soft)',
                              borderRadius: 'var(--radius-sm)',
                              padding: '14px 16px',
                            }}>
                              <div className="text-xs text-muted" style={{ marginBottom: '8px' }}>AI Answer:</div>
                              <p className="text-sm" style={{ color: 'var(--body)', lineHeight: 1.7 }}>
                                {log.answer ?? <em>No answer generated</em>}
                              </p>
                            </div>
                          </td>
                        </tr>
                      )}
                    </>
                  ))}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="pagination">
                <button
                  className="page-btn"
                  id="audit-prev"
                  disabled={offset === 0}
                  onClick={() => changePage(Math.max(0, offset - PAGE_SIZE))}
                >
                  <ChevronLeft size={16} />
                </button>
                <span className="text-xs text-muted">Page {currentPage} of {totalPages}</span>
                <button
                  className="page-btn"
                  id="audit-next"
                  disabled={!data.has_more}
                  onClick={() => changePage(offset + PAGE_SIZE)}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            )}
          </>
        )}
      </main>

      <ToastContainer />
    </div>
  );
}
