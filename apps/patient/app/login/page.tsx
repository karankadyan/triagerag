'use client';

import { useState } from 'react';
import { Bot, LogIn, Stethoscope } from 'lucide-react';
import { requestMagicLink } from '@/lib/api';
import Link from 'next/link';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [devLink, setDevLink] = useState('');
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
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
    <div className="auth-page">
      <div className="auth-card">
        {/* Logo */}
        <div className="auth-logo">
          <Bot size={24} color="var(--orange-500)" />
          MedChat
        </div>

        {!sent ? (
          <>
            <h1 style={{ marginBottom: '0.375rem', fontSize: '1.5rem' }}>Sign in</h1>
            <p style={{ marginBottom: '1.5rem' }}>
              Enter your email and we'll send you a magic link. No password required.
            </p>

            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label htmlFor="login-email">Email address</label>
                <input
                  id="login-email"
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
              <button
                id="send-magic-link-btn"
                className="btn btn-primary btn-full"
                type="submit"
                disabled={loading}
              >
                {loading
                  ? <><span className="spinner" /> Sending…</>
                  : <><LogIn size={15} /> Send Magic Link</>
                }
              </button>
            </form>

            <hr className="divider" />
            <p style={{ textAlign: 'center', fontSize: '0.813rem' }}>
              <Link href="/" style={{ color: 'var(--orange-500)', fontWeight: 500 }}>
                ← Back to chat
              </Link>
            </p>
          </>
        ) : (
          <>
            <div style={{
              width: 52,
              height: 52,
              background: 'var(--orange-100)',
              borderRadius: '50%',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'var(--orange-500)',
              marginBottom: '1rem',
            }}>
              <Stethoscope size={24} />
            </div>
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.375rem' }}>Check your inbox!</h1>
            <p style={{ marginBottom: '1rem' }}>
              We sent a magic link to <strong>{email}</strong>. Click it to sign in — it expires in 15 minutes.
            </p>

            {devLink && (
              <div style={{
                background: 'var(--cream-100)',
                border: '1px solid var(--border-light)',
                borderRadius: 'var(--radius-md)',
                padding: '0.875rem',
                fontSize: '0.75rem',
                wordBreak: 'break-all',
                marginBottom: '1rem',
              }}>
                <p style={{ fontWeight: 600, color: 'var(--coffee-700)', marginBottom: '0.25rem' }}>
                  🛠 Dev mode — magic link (no email sent):
                </p>
                <a href={devLink} style={{ color: 'var(--orange-500)', lineHeight: 1.7 }}>
                  {devLink}
                </a>
              </div>
            )}

            <Link href="/" className="btn btn-ghost btn-full">
              ← Back to chat
            </Link>
          </>
        )}
      </div>
    </div>
  );
}
