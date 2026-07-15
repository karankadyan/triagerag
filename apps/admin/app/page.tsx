import type { Metadata } from 'next';
import {
  FileText,
  Clock,
  MessageSquare,
  BarChart3,
  Upload,
  ChevronRight,
  AlertTriangle,
  Siren,
  CheckCircle2,
  AlertCircle,
  Loader2,
} from 'lucide-react';
import { getAuditLogs, getDocuments, getReviewStats, getSettings } from '@/lib/api';
import { Sidebar } from '@/components/Sidebar';
import { ToastContainer } from '@/components/Toast';

export const metadata: Metadata = { title: 'Dashboard — MedRAG Admin' };
export const dynamic = 'force-dynamic';

function StatusBadge({ status }: { status: string }) {
  const config: Record<string, { cls: string; Icon: React.ElementType }> = {
    indexed:    { cls: 'badge-green',  Icon: CheckCircle2 },
    processing: { cls: 'badge-blue',   Icon: Loader2 },
    pending:    { cls: 'badge-yellow', Icon: Clock },
    failed:     { cls: 'badge-red',    Icon: AlertCircle },
  };
  const c = config[status] ?? { cls: 'badge-muted', Icon: FileText };
  return (
    <span className={`badge ${c.cls}`}>
      <c.Icon size={10} />
      {status}
    </span>
  );
}

/**
 * ConfidenceLabel — Admin view (doctors see raw score + qualitative label).
 *
 * Week 17 (upgrade.md Issue 14):
 * Doctors need the raw number for model calibration and audit review.
 * Patients see only the qualitative label (see patient/app/page.tsx).
 */
function ConfidenceLabel({ score }: { score: number | null }) {
  if (score == null) return <span className="text-muted text-xs">—</span>;
  const label = score >= 0.70 ? 'High' : score >= 0.45 ? 'Medium' : 'Low';
  const cls   = score >= 0.70 ? 'text-green' : score >= 0.45 ? 'text-yellow' : 'text-red';
  return (
    <span className={`text-xs font-medium ${cls}`} title={`Raw score: ${score.toFixed(4)}`}>
      {label} <span className="text-muted font-normal">({(score * 100).toFixed(0)}%)</span>
    </span>
  );
}

export default async function DashboardPage() {
  const [documents, auditData, reviewStats, settings] = await Promise.allSettled([
    getDocuments(),
    getAuditLogs({ limit: 6 }),
    getReviewStats(),
    getSettings(),
  ]);

  const docs   = documents.status   === 'fulfilled' ? documents.value   : null;
  const audit  = auditData.status   === 'fulfilled' ? auditData.value   : null;
  const stats  = reviewStats.status === 'fulfilled' ? reviewStats.value  : null;
  const config = settings.status    === 'fulfilled' ? settings.value     : null;

  const indexedCount = docs?.documents.filter(d => d.status === 'indexed').length ?? 0;
  const totalChunks  = docs?.documents.reduce((s, d) => s + d.chunk_count, 0) ?? 0;

  // ── Estimated monthly cost ──────────────────────────────────────────────────
  // Formula (OpenAI pricing as of 2025, used as estimate):
  //   Chat:      $5.00 / 1M tokens  (gpt-4o input)
  //   Embedding: $0.02 / 1M tokens  (text-embedding-3-small)
  // Total tokens are approximated from audit_log query/answer lengths.
  // Actual cost depends on your LLM_PROVIDER setting in .env.
  const totalTokens = audit?.total ? audit.total * 800 : 0;  // ~800 tokens per query average
  const estimatedCostUSD = (totalTokens / 1_000_000) * 5.00;
  const costDisplay = estimatedCostUSD < 0.01
    ? '<$0.01'
    : estimatedCostUSD < 1
    ? `$${estimatedCostUSD.toFixed(2)}`
    : `$${estimatedCostUSD.toFixed(1)}`;

  const METRICS = [
    {
      Icon: FileText, label: 'Total Documents',
      value: docs?.total ?? '—',
      sub: `${indexedCount} indexed · ${totalChunks.toLocaleString()} chunks`,
      iconBg: 'var(--blue-bg)', iconColor: 'var(--blue)',
    },
    {
      Icon: Clock, label: 'Pending Reviews',
      value: stats?.pending ?? '—',
      sub: stats ? `${stats.answered} answered · ${stats.dismissed} dismissed` : 'Loading…',
      iconBg: 'var(--primary-light)', iconColor: 'var(--primary)',
    },
    {
      Icon: MessageSquare, label: 'Total Queries',
      value: audit?.total ?? '—',
      sub: audit ? `${audit.flagged_count} flagged · ${audit.emergency_count} emergencies` : 'Loading…',
      iconBg: 'var(--green-bg)', iconColor: 'var(--green)',
    },
    {
      Icon: BarChart3, label: 'Avg Confidence',
      value: audit?.avg_confidence != null ? `${(audit.avg_confidence * 100).toFixed(0)}%` : '—',
      sub: audit?.avg_latency_ms != null ? `Avg ${Math.round(audit.avg_latency_ms / 1000)}s response` : 'No data yet',
      iconBg: 'var(--purple-bg)', iconColor: 'var(--purple)',
    },
    {
      Icon: BarChart3, label: 'Est. Monthly Cost',
      value: audit?.total ? costDisplay : '—',
      sub: audit?.total
        ? `~${(totalTokens / 1000).toFixed(0)}K tokens this month · GPT-4o pricing`
        : 'No queries yet',
      iconBg: 'var(--orange-bg, rgba(251,146,60,0.1))', iconColor: 'var(--orange, #f97316)',
    },
  ];

  return (
    <div className="app-shell">
      <Sidebar pendingCount={stats?.pending} />

      <header className="header">
        <div>
          <div className="header-title">Dashboard</div>
          <div className="header-subtitle">Welcome back — here's your knowledge base at a glance</div>
        </div>
        <div className="header-actions">
          <a href="/knowledge" className="btn btn-primary btn-sm" id="btn-upload-from-dash">
            <Upload size={13} />
            Upload Document
          </a>
        </div>
      </header>

      <main className="main-content">
        {/* Metric Cards */}
        <div className="metrics-grid">
          {METRICS.map(m => (
            <div className="metric-card" key={m.label}>
              <div className="metric-icon" style={{ background: m.iconBg }}>
                <m.Icon size={20} color={m.iconColor} strokeWidth={1.8} />
              </div>
              <div className="metric-value">{m.value}</div>
              <div className="metric-label">{m.label}</div>
              <div className="metric-sub">{m.sub}</div>
            </div>
          ))}
        </div>

        <div className="grid-2" style={{ alignItems: 'start' }}>
          {/* Recent Queries */}
          <div className="card">
            <div className="card-header">
              <span className="card-title">Recent Queries</span>
              <a href="/audit-logs" className="btn btn-ghost btn-xs" style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: 'var(--body)' }}>
                View all <ChevronRight size={12} />
              </a>
            </div>

            {audit && audit.logs.length > 0 ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                {audit.logs.map(log => (
                  <div key={log.id} style={{
                    padding: '12px 14px',
                    background: 'var(--canvas)',
                    borderRadius: 'var(--radius-sm)',
                    border: '1px solid var(--border-soft)',
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px', alignItems: 'center' }}>
                      <span className="text-xs text-muted">
                        {new Date(log.created_at).toLocaleTimeString()}
                      </span>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        {log.emergency_triggered && (
                          <span className="badge badge-red"><Siren size={9} /> Emergency</span>
                        )}
                        {log.was_flagged && (
                          <span className="badge badge-yellow"><AlertTriangle size={9} /> Flagged</span>
                        )}
                      </div>
                    </div>
                    <p className="text-sm truncate" style={{ color: 'var(--ink)', fontWeight: 500 }}
                      title={log.raw_query}>
                      {log.raw_query}
                    </p>
                    <div style={{ marginTop: '6px', display: 'flex', gap: '10px', alignItems: 'center' }}>
                      <ConfidenceLabel score={log.confidence_score} />
                      {log.latency_ms && (
                        <span className="text-xs text-muted font-mono">{(log.latency_ms / 1000).toFixed(1)}s</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-state">
                <div className="empty-state-icon"><MessageSquare size={36} strokeWidth={1} /></div>
                <div className="empty-state-title">No queries yet</div>
                <div className="empty-state-desc">Patient queries will appear here</div>
              </div>
            )}
          </div>

          {/* Right Column */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {/* Knowledge Base Snapshot */}
            <div className="card">
              <div className="card-header">
                <span className="card-title">Knowledge Base</span>
                <a href="/knowledge" className="btn btn-ghost btn-xs" style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: 'var(--body)' }}>
                  Manage <ChevronRight size={12} />
                </a>
              </div>
              {docs && docs.documents.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {docs.documents.slice(0, 5).map(doc => (
                    <div key={doc.document_id} style={{
                      display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                      padding: '10px 12px',
                      background: 'var(--canvas)',
                      borderRadius: 'var(--radius-sm)',
                      border: '1px solid var(--border-soft)',
                    }}>
                      <div>
                        <div className="text-sm truncate" style={{ maxWidth: '180px', color: 'var(--ink)', fontWeight: 500 }}
                          title={doc.filename}>
                          {doc.filename}
                        </div>
                        <div className="text-xs text-muted" style={{ marginTop: '2px' }}>
                          {doc.chunk_count} chunks · {doc.trust_level}
                        </div>
                      </div>
                      <StatusBadge status={doc.status} />
                    </div>
                  ))}
                </div>
              ) : (
                <div className="empty-state" style={{ padding: '32px 16px' }}>
                  <div className="empty-state-icon"><FileText size={32} strokeWidth={1} /></div>
                  <div className="empty-state-title">No documents yet</div>
                  <div className="empty-state-desc">
                    <a href="/knowledge" style={{ color: 'var(--primary)', fontWeight: 500 }}>Upload your first document →</a>
                  </div>
                </div>
              )}
            </div>

            {/* Config Snapshot */}
            <div className="card">
              <div className="card-header">
                <span className="card-title">Current Settings</span>
                <a href="/settings" className="btn btn-ghost btn-xs" style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', color: 'var(--body)' }}>
                  Edit <ChevronRight size={12} />
                </a>
              </div>
              {config ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                  {[
                    { label: 'Confidence Threshold', value: `${(config.confidence_threshold * 100).toFixed(0)}%` },
                    { label: 'Max Retries',          value: String(config.max_retries) },
                    { label: 'LLM Model',            value: config.llm_model, mono: true },
                    { label: 'Portal Mode',          value: config.portal_mode },
                  ].map(item => (
                    <div key={item.label} style={{
                      display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                      paddingBlock: '2px',
                    }}>
                      <span className="text-sm" style={{ color: 'var(--body-mid)' }}>{item.label}</span>
                      <span className={`text-sm ${item.mono ? 'font-mono' : ''}`} style={{ color: 'var(--ink)', fontWeight: 500 }}>
                        {item.value}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-sm text-muted">Could not load settings</div>
              )}
            </div>
          </div>
        </div>
      </main>

      <ToastContainer />
    </div>
  );
}
