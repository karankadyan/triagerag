'use client';
import { useEffect, useState } from 'react';
import {
  Save,
  RotateCcw,
  SlidersHorizontal,
  FileText,
  Cpu,
  Globe,
  Info,
  Server,
  Loader2,
} from 'lucide-react';
import { Sidebar } from '@/components/Sidebar';
import { ToastContainer, showToast } from '@/components/Toast';
import { getSettings, updateSettings, type Settings } from '@/lib/api';

const PORTAL_MODES = [
  { key: 'standalone',  label: 'Standalone',  Icon: Server },
  { key: 'integrated',  label: 'Integrated',  Icon: Globe  },
  { key: 'demo',        label: 'Demo',         Icon: Cpu    },
];

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [draft, setDraft]       = useState<Partial<Settings>>({});
  const [loading, setLoading]   = useState(true);
  const [saving, setSaving]     = useState(false);
  const [dirty, setDirty]       = useState(false);

  useEffect(() => {
    getSettings()
      .then(s => { setSettings(s); setDraft(s); })
      .catch(() => showToast('Failed to load settings', 'error'))
      .finally(() => setLoading(false));
  }, []);

  const set = <K extends keyof Settings>(key: K, value: Settings[K]) => {
    setDraft(d => ({ ...d, [key]: value }));
    setDirty(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      const res = await updateSettings({
        confidence_threshold: draft.confidence_threshold,
        disclaimer:           draft.disclaimer,
        max_retries:          draft.max_retries,
        llm_model:            draft.llm_model,
        portal_mode:          draft.portal_mode,
      });
      setSettings(res.settings);
      setDraft(res.settings);
      setDirty(false);
      showToast(`Saved: ${res.fields_changed.join(', ')}`);
    } catch (e: any) {
      showToast(e.message ?? 'Save failed', 'error');
    }
    setSaving(false);
  };

  const reset = () => { if (settings) { setDraft(settings); setDirty(false); } };
  const threshold = draft.confidence_threshold ?? 0.65;

  const thresholdColor = threshold >= 0.75 ? 'var(--green)' : threshold >= 0.5 ? 'var(--yellow)' : 'var(--red)';
  const thresholdLabel = threshold >= 0.75 ? 'Strict' : threshold >= 0.5 ? 'Balanced' : 'Lenient';

  return (
    <div className="app-shell">
      <Sidebar />

      <header className="header">
        <div>
          <div className="header-title">Settings</div>
          <div className="header-subtitle">
            {settings?.updated_at
              ? `Last saved: ${new Date(settings.updated_at).toLocaleString()}`
              : 'Configure your AI assistant parameters'}
          </div>
        </div>
        <div className="header-actions">
          {dirty && (
            <>
              <button id="btn-reset" className="btn btn-tertiary btn-sm" onClick={reset} disabled={saving}>
                <RotateCcw size={13} />
                Reset
              </button>
              <button id="btn-save" className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
                {saving ? <Loader2 size={13} style={{ animation: 'spin 1s linear infinite' }} /> : <Save size={13} />}
                {saving ? 'Saving…' : 'Save Changes'}
              </button>
            </>
          )}
        </div>
      </header>

      <main className="main-content">
        {loading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {[...Array(4)].map((_, i) => <div key={i} className="skeleton" style={{ height: '120px' }} />)}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', maxWidth: '700px' }}>

            {/* Confidence Threshold */}
            <div className="card">
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <SlidersHorizontal size={16} color="var(--body)" />
                  <span className="card-title">Confidence Threshold</span>
                </div>
                <span className="badge badge-blue" style={{ fontSize: '0.95rem', padding: '6px 14px', fontWeight: 700 }}>
                  {(threshold * 100).toFixed(0)}%
                </span>
              </div>
              <p className="text-sm text-muted" style={{ marginBottom: '16px' }}>
                Answers below this score are flagged for human review. Lower = more answers; Higher = stricter.
              </p>
              <input
                id="input-confidence"
                type="range"
                className="range-input"
                min={0.3} max={0.95} step={0.05}
                value={threshold}
                onChange={e => set('confidence_threshold', parseFloat(e.target.value))}
              />
              <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '6px' }}>
                <span className="text-xs text-muted">30% — lenient</span>
                <span className="text-xs text-muted">95% — strict</span>
              </div>
              <div style={{ marginTop: '16px', display: 'flex', gap: '8px', alignItems: 'center' }}>
                <div style={{ flex: 1 }}>
                  <div className="progress-bar">
                    <div className="progress-fill" style={{ width: `${threshold * 100}%` }} />
                  </div>
                </div>
                <span className="text-xs font-medium" style={{ color: thresholdColor }}>
                  {thresholdLabel}
                </span>
              </div>
            </div>

            {/* Disclaimer */}
            <div className="card">
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <FileText size={16} color="var(--body)" />
                  <span className="card-title">Medical Disclaimer</span>
                </div>
              </div>
              <p className="text-sm text-muted" style={{ marginBottom: '12px' }}>
                Appended to every AI response shown to patients.
              </p>
              <div className="form-group">
                <textarea
                  id="input-disclaimer"
                  className="input"
                  rows={4}
                  value={draft.disclaimer ?? ''}
                  onChange={e => set('disclaimer', e.target.value)}
                />
              </div>
            </div>

            {/* Model & Retries */}
            <div className="card">
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <Cpu size={16} color="var(--body)" />
                  <span className="card-title">Model Configuration</span>
                </div>
              </div>
              <div className="grid-2">
                <div className="form-group">
                  <label className="form-label" htmlFor="input-llm-model">LLM Model</label>
                  <input
                    id="input-llm-model"
                    className="input font-mono"
                    value={draft.llm_model ?? ''}
                    onChange={e => set('llm_model', e.target.value)}
                    placeholder="e.g. llama3.2:3b"
                  />
                  <div className="form-hint">Ollama model name. Must be pulled locally.</div>
                </div>
                <div className="form-group">
                  <label className="form-label" htmlFor="input-max-retries">Max Retries</label>
                  <input
                    id="input-max-retries"
                    type="number"
                    className="input"
                    min={1} max={10}
                    value={draft.max_retries ?? 3}
                    onChange={e => set('max_retries', parseInt(e.target.value))}
                  />
                  <div className="form-hint">Retries on low-confidence answers</div>
                </div>
              </div>
              <div className="form-group" style={{ marginTop: '16px' }}>
                <label className="form-label" htmlFor="input-embedding-model">Embedding Model (read-only)</label>
                <input
                  id="input-embedding-model"
                  className="input font-mono"
                  value={draft.embedding_model ?? ''}
                  disabled
                  style={{ opacity: 0.5 }}
                />
                <div className="form-hint">
                  Changing the embedding model requires reindexing all documents.
                </div>
              </div>
            </div>

            {/* Portal Mode */}
            <div className="card">
              <div className="card-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <Globe size={16} color="var(--body)" />
                  <span className="card-title">Portal Mode</span>
                </div>
              </div>
              <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
                {PORTAL_MODES.map(({ key, label, Icon }) => (
                  <button
                    key={key}
                    id={`portal-mode-${key}`}
                    className={`btn ${draft.portal_mode === key ? 'btn-primary' : 'btn-tertiary'}`}
                    onClick={() => set('portal_mode', key)}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '7px' }}
                  >
                    <Icon size={14} />
                    {label}
                  </button>
                ))}
              </div>
              {draft.portal_mode === 'demo' && (
                <div className="alert alert-warning" style={{ marginTop: '12px' }}>
                  <Info size={16} className="alert-icon" />
                  Demo mode — responses may include synthetic data
                </div>
              )}
            </div>

            {dirty && (
              <div className="alert alert-info">
                <Info size={16} className="alert-icon" />
                <span>You have unsaved changes. Click <strong>Save Changes</strong> in the header to apply.</span>
              </div>
            )}
          </div>
        )}
      </main>

      <ToastContainer />
    </div>
  );
}
