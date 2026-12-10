import { FormEvent, useEffect, useState } from 'react';
import { ArrowLeft, Eye, EyeOff, KeyRound, Lock, Mail, ShieldCheck } from 'lucide-react';
import { apiRequest } from '../lib/api';

interface LoginPageProps {
  onSuccess: () => Promise<void>;
  externalError?: string | null;
}

interface Step1Response {
  step: string;
  challenge_token: string;
  masked_email: string;
  expires_in_seconds: number;
  resend_after_seconds: number;
}

export function LoginPage({ onSuccess, externalError }: LoginPageProps) {
  const [step, setStep] = useState<'credentials' | 'otp'>('credentials');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);

  const [challengeToken, setChallengeToken] = useState('');
  const [maskedEmail, setMaskedEmail] = useState('');
  const [code, setCode] = useState('');
  const [resendSeconds, setResendSeconds] = useState(0);

  const [error, setError] = useState<string | null>(externalError || null);
  const [info, setInfo] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (resendSeconds <= 0) return;
    const timer = setInterval(() => {
      setResendSeconds((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [resendSeconds]);

  async function handleStep1Submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setLoading(true);
    try {
      const res = await apiRequest<Step1Response>('/api/auth/login-step1', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), password }),
      });
      setChallengeToken(res.challenge_token);
      setMaskedEmail(res.masked_email);
      setResendSeconds(res.resend_after_seconds || 60);
      setCode('');
      setStep('otp');
      setInfo(`6-digit verification code sent to ${res.masked_email}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to sign in');
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifySubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setLoading(true);
    try {
      await apiRequest('/api/auth/verify-code', {
        method: 'POST',
        body: JSON.stringify({
          challenge_token: challengeToken,
          code: code.trim(),
        }),
      });
      await onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid verification code');
    } finally {
      setLoading(false);
    }
  }

  async function handleResend() {
    if (resendSeconds > 0 || !challengeToken) return;
    setError(null);
    setInfo(null);
    setLoading(true);
    try {
      const res = await apiRequest<{ challenge_token: string; resend_after_seconds: number }>(
        '/api/auth/resend-code',
        {
          method: 'POST',
          body: JSON.stringify({ challenge_token: challengeToken }),
        },
      );
      setChallengeToken(res.challenge_token);
      setResendSeconds(res.resend_after_seconds || 60);
      setInfo(`A new 6-digit code was sent to ${maskedEmail}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not resend code');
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
            <div
              style={{
                fontSize: 12,
                color: 'var(--text-muted)',
                letterSpacing: '0.06em',
                textTransform: 'uppercase',
              }}
            >
              {step === 'credentials' ? 'Step 1 of 2 · Sign In' : 'Step 2 of 2 · Email Verification'}
            </div>
          </div>
        </div>

        {step === 'credentials' ? (
          <form onSubmit={handleStep1Submit} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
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
              <div style={{ position: 'relative' }}>
                <input
                  id="login-password"
                  className="input"
                  style={{ paddingRight: 42 }}
                  type={showPassword ? 'text' : 'password'}
                  required
                  autoComplete="current-password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button
                  type="button"
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPassword((v) => !v)}
                  style={{
                    position: 'absolute',
                    right: 10,
                    top: '50%',
                    transform: 'translateY(-50%)',
                    background: 'transparent',
                    border: 'none',
                    color: 'var(--text-muted)',
                    cursor: 'pointer',
                    padding: 4,
                  }}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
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
              {loading ? 'Verifying...' : 'Continue'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleVerifySubmit} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                background: 'var(--accent-soft)',
                border: '1px solid rgba(212, 168, 83, 0.28)',
                fontSize: 13,
                display: 'flex',
                alignItems: 'center',
                gap: 8,
              }}
            >
              <Mail size={15} style={{ color: 'var(--accent)', flexShrink: 0 }} />
              <span>{info || `Enter the 6-digit code sent to ${maskedEmail}`}</span>
            </div>

            <div>
              <label className="label" htmlFor="otp-code">
                6-Digit Verification Code
              </label>
              <input
                id="otp-code"
                className="input mono"
                type="text"
                inputMode="numeric"
                pattern="\d{6}"
                maxLength={6}
                autoComplete="one-time-code"
                autoFocus
                required
                placeholder="123456"
                style={{ textAlign: 'center', fontSize: 22, letterSpacing: '0.28em' }}
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              />
            </div>

            {error && (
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
                {error}
              </div>
            )}

            <button
              className="btn btn-primary"
              type="submit"
              disabled={loading || code.length !== 6}
              style={{ height: 44 }}
            >
              <KeyRound size={15} />
              {loading ? 'Checking code...' : 'Verify & Sign In'}
            </button>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
              <button
                type="button"
                className="btn"
                style={{ padding: '7px 12px', fontSize: 12 }}
                onClick={() => {
                  setStep('credentials');
                  setError(null);
                  setInfo(null);
                  setCode('');
                }}
              >
                <ArrowLeft size={13} /> Back
              </button>

              <button
                type="button"
                className="btn"
                style={{ padding: '7px 12px', fontSize: 12 }}
                disabled={resendSeconds > 0 || loading}
                onClick={handleResend}
              >
                {resendSeconds > 0 ? `Resend in ${resendSeconds}s` : 'Resend Code'}
              </button>
            </div>
          </form>
        )}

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
