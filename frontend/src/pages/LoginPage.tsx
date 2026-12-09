import { FormEvent, useState } from 'react';
import { Lock, ShieldCheck } from 'lucide-react';
import { supabase } from '../lib/supabase';

interface LoginPageProps {
  onSuccess: () => Promise<void>;
  externalError?: string | null;
}

export function LoginPage({ onSuccess, externalError }: LoginPageProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(externalError || null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const { error: authErr } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (authErr) {
        setError(authErr.message);
        return;
      }
      await onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign in');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        padding: 24,
        background:
          'radial-gradient(circle at 50% 0%, rgba(212,168,83,0.12), transparent 55%), var(--bg)',
      }}
    >
      <div className="card fade-in" style={{ width: '100%', maxWidth: 420, padding: 36 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 28 }}>
          <div className="brand-emblem" style={{ width: 44, height: 44, fontSize: 24 }}>
            Z
          </div>
          <div>
            <h1 className="display-heading" style={{ fontSize: 26, margin: 0 }}>
              Zodiac HR Consultants
            </h1>
            <div style={{ fontSize: 12, color: 'var(--text-muted)', letterSpacing: '0.06em', textTransform: 'uppercase' }}>
              BDE Voice Caller Console
            </div>
          </div>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <div>
            <label className="label" htmlFor="login-email">
              Work Email
            </label>
            <input
              id="login-email"
              className="input"
              type="email"
              required
              autoComplete="email"
              placeholder="admin@zodiac-hr.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div>
            <label className="label" htmlFor="login-password">
              Password
            </label>
            <input
              id="login-password"
              className="input"
              type="password"
              required
              autoComplete="current-password"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          {(error || externalError) && (
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                background: 'rgba(248, 113, 113, 0.1)',
                border: '1px solid rgba(248, 113, 113, 0.3)',
                color: 'var(--danger)',
                fontSize: 13,
              }}
            >
              {error || externalError}
            </div>
          )}

          <button className="btn btn-primary" type="submit" disabled={loading} style={{ height: 44 }}>
            <Lock size={15} />
            {loading ? 'Signing in...' : 'Sign In'}
          </button>
        </form>

        <div
          style={{
            marginTop: 22,
            paddingTop: 16,
            borderTop: '1px solid var(--border)',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            fontSize: 12,
            color: 'var(--text-muted)',
          }}
        >
          <ShieldCheck size={14} style={{ color: 'var(--accent)', flexShrink: 0 }} />
          <span>Authorized team access only. Accounts are provisioned by Admin.</span>
        </div>
      </div>
    </div>
  );
}

