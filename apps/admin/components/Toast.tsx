'use client';
import { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, Info } from 'lucide-react';

export type ToastType = 'success' | 'error' | 'info';
export interface Toast { id: number; message: string; type: ToastType; }

let toastListeners: ((t: Toast) => void)[] = [];
let nextId = 1;

export function showToast(message: string, type: ToastType = 'success') {
  const toast: Toast = { id: nextId++, message, type };
  toastListeners.forEach(fn => fn(toast));
}

const TOAST_ICONS: Record<ToastType, React.ElementType> = {
  success: CheckCircle2,
  error:   XCircle,
  info:    Info,
};

const TOAST_COLORS: Record<ToastType, string> = {
  success: 'var(--green)',
  error:   'var(--red)',
  info:    'var(--blue)',
};

export function ToastContainer() {
  const [toasts, setToasts] = useState<Toast[]>([]);

  useEffect(() => {
    const handler = (t: Toast) => {
      setToasts(prev => [...prev, t]);
      setTimeout(() => setToasts(prev => prev.filter(x => x.id !== t.id)), 3500);
    };
    toastListeners.push(handler);
    return () => { toastListeners = toastListeners.filter(fn => fn !== handler); };
  }, []);

  if (!toasts.length) return null;
  return (
    <div className="toast-container" role="status" aria-live="polite">
      {toasts.map(t => {
        const Icon = TOAST_ICONS[t.type];
        return (
          <div key={t.id} className={`toast toast-${t.type}`}>
            <Icon size={16} color={TOAST_COLORS[t.type]} strokeWidth={2.5} />
            <span>{t.message}</span>
          </div>
        );
      })}
    </div>
  );
}
