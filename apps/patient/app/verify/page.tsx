'use client';

import { Suspense, useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Bot, CheckCircle, XCircle } from 'lucide-react';
import { verifyMagicToken } from '@/lib/api';
import Link from 'next/link';

// Inner component that uses useSearchParams — must be inside Suspense
function VerifyContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get('token');

  const [status, setStatus] = useState<'verifying' | 'success' | 'error'>('verifying');
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!token) {
      setStatus('error');
      setErrorMsg('No token found in URL. Please request a new magic link.');
      return;
    }

    verifyMagicToken(token)
      .then(() => {
        setStatus('success');
        // Redirect to chat after 1.5 s
        setTimeout(() => router.push('/'), 1500);
      })
      .catch((err: Error) => {
        setStatus('error');
        setErrorMsg(err.message);
      });
  }, [token, router]);

  return (
    <div className="auth-page">
      <div className="auth-card" style={{ textAlign: 'center' }}>
        <div className="auth-logo" style={{ justifyContent: 'center', marginBottom: '1.5rem' }}>
          <Bot size={24} color="var(--orange-500)" />
          MedChat
        </div>

        {status === 'verifying' && (
          <>
            <div style={{ margin: '0 auto 1rem', width: 52, height: 52, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <div className="spinner" style={{ width: 36, height: 36, borderColor: 'var(--orange-200)', borderTopColor: 'var(--orange-500)' }} />
            </div>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.375rem' }}>Verifying…</h1>
            <p>Checking your magic link. This takes a moment.</p>
          </>
        )}

        {status === 'success' && (
          <>
            <div style={{ margin: '0 auto 1rem', color: '#16a34a' }}>
              <CheckCircle size={52} strokeWidth={1.5} />
            </div>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.375rem' }}>You're signed in! ✓</h1>
            <p>Redirecting you to the chat…</p>
          </>
        )}

        {status === 'error' && (
          <>
            <div style={{ margin: '0 auto 1rem', color: 'var(--error-500)' }}>
              <XCircle size={52} strokeWidth={1.5} />
            </div>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.375rem' }}>Link expired</h1>
            <p style={{ marginBottom: '1.25rem' }}>{errorMsg}</p>
            <Link href="/login" className="btn btn-primary btn-full">
              Request a new magic link
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

// Required: wrap in Suspense for Next.js 14 App Router static generation
export default function VerifyPage() {
  return (
    <Suspense fallback={
      <div className="auth-page">
        <div className="auth-card" style={{ textAlign: 'center' }}>
          <div style={{ margin: '0 auto', width: 36, height: 36 }}>
            <div className="spinner" style={{ width: 36, height: 36, borderColor: 'var(--orange-200)', borderTopColor: 'var(--orange-500)' }} />
          </div>
        </div>
      </div>
    }>
      <VerifyContent />
    </Suspense>
  );
}
