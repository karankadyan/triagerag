'use client';
import { useEffect, useRef, useState } from 'react';
import {
  UploadCloud,
  Trash2,
  RefreshCw,
  FileText,
  CheckCircle2,
  Loader2,
  Clock,
  AlertCircle,
  ShieldCheck,
  Star,
  BookMarked,
} from 'lucide-react';
import { Sidebar } from '@/components/Sidebar';
import { ToastContainer, showToast } from '@/components/Toast';
import { getDocuments, uploadDocument, deleteDocument, type Document } from '@/lib/api';

const TRUST_LEVELS = ['standard', 'primary', 'supplementary'];
const DOC_TYPES    = ['guideline', 'textbook', 'research', 'notes'];
const SPECIALTIES  = ['General', 'Cardiology', 'Neurology', 'Endocrinology', 'Oncology', 'Pediatrics'];

const STATUS_CONFIG: Record<string, { cls: string; Icon: React.ElementType; label: string }> = {
  indexed:    { cls: 'badge-green',  Icon: CheckCircle2, label: 'indexed'    },
  processing: { cls: 'badge-blue',   Icon: Loader2,      label: 'processing' },
  pending:    { cls: 'badge-yellow', Icon: Clock,        label: 'pending'    },
  failed:     { cls: 'badge-red',    Icon: AlertCircle,  label: 'failed'     },
};

const TRUST_CONFIG: Record<string, { cls: string; Icon: React.ElementType }> = {
  primary:       { cls: 'badge-orange', Icon: Star       },
  standard:      { cls: 'badge-muted',  Icon: ShieldCheck },
  supplementary: { cls: 'badge-purple', Icon: BookMarked  },
};

function StatusBadge({ status }: { status: string }) {
  const c = STATUS_CONFIG[status] ?? { cls: 'badge-muted', Icon: FileText, label: status };
  return (
    <span className={`badge ${c.cls}`}>
      <c.Icon size={10} />
      {c.label ?? status}
    </span>
  );
}

function TrustBadge({ level }: { level: string }) {
  const c = TRUST_CONFIG[level] ?? { cls: 'badge-muted', Icon: ShieldCheck };
  return (
    <span className={`badge ${c.cls}`}>
      <c.Icon size={10} />
      {level}
    </span>
  );
}

const FILTER_LABELS: Record<string, string> = {
  all: 'All', indexed: 'Indexed', processing: 'Processing', failed: 'Failed',
};

export default function KnowledgePage() {
  const [docs, setDocs]           = useState<Document[]>([]);
  const [loading, setLoading]     = useState(true);
  const [dragging, setDragging]   = useState(false);
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting]   = useState<string | null>(null);
  const [filter, setFilter]       = useState('all');
  const [uploadMeta, setUploadMeta] = useState({
    doc_type: '', specialty: '', trust_level: 'standard',
  });
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    try {
      const res = await getDocuments();
      setDocs(res.documents);
    } catch { /**/ }
    setLoading(false);
  };

  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (docs.some(d => d.status === 'processing' || d.status === 'pending')) {
      const id = setInterval(load, 4000);
      return () => clearInterval(id);
    }
  }, [docs]);

  const handleFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    setUploading(true);
    try {
      for (const file of Array.from(files)) {
        if (!file.name.match(/\.(pdf|docx?|txt|md)$/i)) {
          showToast(`Unsupported: ${file.name}`, 'error'); continue;
        }
        await uploadDocument(file, uploadMeta);
        showToast(`${file.name} queued for processing`);
      }
      await load();
    } catch (e: any) {
      showToast(e.message ?? 'Upload failed', 'error');
    }
    setUploading(false);
  };

  const handleDelete = async (doc: Document) => {
    if (!confirm(`Delete "${doc.filename}"? This removes all ${doc.chunk_count} chunks.`)) return;
    setDeleting(doc.document_id);
    try {
      await deleteDocument(doc.document_id);
      showToast(`"${doc.filename}" deleted`);
      await load();
    } catch (e: any) {
      showToast(e.message ?? 'Delete failed', 'error');
    }
    setDeleting(null);
  };

  const filterCounts: Record<string, number> = {
    all: docs.length,
    indexed:    docs.filter(d => d.status === 'indexed').length,
    processing: docs.filter(d => d.status === 'processing').length,
    failed:     docs.filter(d => d.status === 'failed').length,
  };
  const displayed = filter === 'all' ? docs : docs.filter(d => d.status === filter);

  return (
    <div className="app-shell">
      <Sidebar />

      <header className="header">
        <div>
          <div className="header-title">Knowledge Base</div>
          <div className="header-subtitle">
            {docs.length} document{docs.length !== 1 ? 's' : ''} ·{' '}
            {docs.reduce((s, d) => s + d.chunk_count, 0).toLocaleString()} total chunks
          </div>
        </div>
      </header>

      <main className="main-content">

        {/* Upload Zone */}
        <div
          className={`upload-zone mb-6 ${dragging ? 'dragging' : ''}`}
          id="upload-zone"
          onClick={() => fileInputRef.current?.click()}
          onDragOver={e => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={e => { e.preventDefault(); setDragging(false); handleFiles(e.dataTransfer.files); }}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.docx,.doc,.txt,.md"
            onChange={e => handleFiles(e.target.files)}
          />
          <div style={{ marginBottom: '10px', color: uploading ? 'var(--primary)' : 'var(--body-mid)' }}>
            {uploading
              ? <Loader2 size={40} strokeWidth={1.5} style={{ animation: 'spin 1s linear infinite' }} />
              : <UploadCloud size={40} strokeWidth={1.2} />}
          </div>
          <div className="text-base font-semibold" style={{ color: 'var(--ink)' }}>
            {uploading ? 'Uploading…' : 'Drop files here or click to browse'}
          </div>
          <div className="text-sm text-muted mt-1">PDF, DOCX, TXT, Markdown · up to 50 MB</div>

          {/* Metadata selectors */}
          <div
            style={{ display: 'flex', gap: '10px', marginTop: '20px', flexWrap: 'wrap', justifyContent: 'center' }}
            onClick={e => e.stopPropagation()}
          >
            {[
              { id: 'select-trust-level', val: uploadMeta.trust_level, opts: TRUST_LEVELS, key: 'trust_level' as const, placeholder: null },
              { id: 'select-doc-type',    val: uploadMeta.doc_type,    opts: DOC_TYPES,    key: 'doc_type'    as const, placeholder: '— type —' },
              { id: 'select-specialty',   val: uploadMeta.specialty,   opts: SPECIALTIES,  key: 'specialty'   as const, placeholder: '— specialty —' },
            ].map(({ id, val, opts, key, placeholder }) => (
              <select
                key={id}
                id={id}
                className="input select"
                style={{ width: '160px' }}
                value={val}
                onChange={e => setUploadMeta(m => ({ ...m, [key]: e.target.value }))}
              >
                {placeholder && <option value="">{placeholder}</option>}
                {opts.map(o => <option key={o} value={o}>{o}</option>)}
              </select>
            ))}
          </div>
        </div>

        {/* Filter + Refresh row */}
        <div style={{ display: 'flex', gap: '8px', marginBottom: '16px', alignItems: 'center' }}>
          {(['all', 'indexed', 'processing', 'failed'] as const).map(f => (
            <button
              key={f}
              id={`filter-${f}`}
              className={`btn btn-sm ${filter === f ? 'btn-secondary' : 'btn-tertiary'}`}
              onClick={() => setFilter(f)}
            >
              {FILTER_LABELS[f]}
              <span className="text-xs" style={{ opacity: 0.65, fontWeight: 400, marginLeft: '2px' }}>
                {filterCounts[f]}
              </span>
            </button>
          ))}
          <button
            id="btn-refresh"
            className="btn btn-tertiary btn-sm"
            style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: '6px' }}
            onClick={load}
          >
            <RefreshCw size={13} />
            Refresh
          </button>
        </div>

        {/* Documents Table */}
        {loading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {[...Array(4)].map((_, i) => <div key={i} className="skeleton" style={{ height: '52px' }} />)}
          </div>
        ) : displayed.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-icon"><FileText size={44} strokeWidth={1} /></div>
            <div className="empty-state-title">No documents yet</div>
            <div className="empty-state-desc">Upload medical guidelines, textbooks, or research papers above</div>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Filename</th>
                  <th>Status</th>
                  <th>Trust</th>
                  <th>Type</th>
                  <th style={{ textAlign: 'end' }}>Chunks</th>
                  <th style={{ textAlign: 'end' }}>Uploaded</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {displayed.map(doc => (
                  <tr key={doc.document_id}>
                    <td>
                      <div className="truncate font-medium" style={{ maxWidth: '240px', color: 'var(--ink)' }}
                        title={doc.filename}>
                        {doc.filename}
                      </div>
                      {doc.specialty && <div className="text-xs text-muted">{doc.specialty}</div>}
                    </td>
                    <td><StatusBadge status={doc.status} /></td>
                    <td><TrustBadge level={doc.trust_level} /></td>
                    <td><span className="text-xs text-muted">{doc.doc_type ?? '—'}</span></td>
                    <td className="text-right font-mono text-xs">{doc.chunk_count.toLocaleString()}</td>
                    <td className="text-right text-xs text-muted">
                      {new Date(doc.created_at).toLocaleDateString()}
                    </td>
                    <td className="text-right">
                      <button
                        id={`delete-doc-${doc.document_id.slice(0, 8)}`}
                        className="btn btn-danger btn-xs"
                        disabled={deleting === doc.document_id || doc.status === 'processing'}
                        title={doc.status === 'processing' ? 'Cannot delete while processing' : 'Delete document'}
                        onClick={() => handleDelete(doc)}
                      >
                        {deleting === doc.document_id
                          ? <Loader2 size={12} style={{ animation: 'spin 1s linear infinite' }} />
                          : <Trash2 size={12} />}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>

      <ToastContainer />
    </div>
  );
}
