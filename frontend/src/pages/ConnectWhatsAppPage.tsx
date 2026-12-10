import { FormEvent, useCallback, useEffect, useState } from 'react';
import { CheckCircle2, KeyRound, RefreshCw, RotateCcw, Send, Smartphone } from 'lucide-react';
import { apiRequest } from '../lib/api';

interface WaStatus {
  status: string;
  ready: boolean;
  has_qr?: boolean;
  rate_limit_ms?: number;
  error?: string | null;
}

interface WaQr {
  ready: boolean;
  status: string;
  qr_data_url: string | null;
  error?: string | null;
}

export function ConnectWhatsAppPage() {
  const [status, setStatus] = useState<WaStatus | null>(null);
  const [qr, setQr] = useState<WaQr | null>(null);
  const [pairPhone, setPairPhone] = useState('');
  const [pairingCode, setPairingCode] = useState<string | null>(null);
  const [pairingBusy, setPairingBusy] = useState(false);
  const [pairError, setPairError] = useState<string | null>(null);

  const [testPhone, setTestPhone] = useState('');
  const [testMessage, setTestMessage] = useState('Hello from Zodiac HR Consultants!');
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const st = await apiRequest<WaStatus>('/api/whatsapp/status');
      setStatus(st);
      if (!st.ready) {
        const q = await apiRequest<WaQr>('/api/whatsapp/qr');
        setQr(q);
      } else {
        setQr(null);
        setPairingCode(null);
      }
    } catch (err) {
      setStatus({ status: 'unreachable', ready: false, error: err instanceof Error ? err.message : 'Error' });
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 2500);
    return () => clearInterval(timer);
  }, [refresh]);

  async function handleResetSession() {
    setPairError(null);
    setPairingCode(null);
    await apiRequest('/api/whatsapp/reset', { method: 'POST' });
    setTimeout(refresh, 1000);
  }

  async function handlePairingCode(e: FormEvent) {
    e.preventDefault();
    setPairError(null);
    setPairingCode(null);
    setPairingBusy(true);
    try {
      const res = await apiRequest<{ pairing_code: string }>('/api/whatsapp/pairing-code', {
        method: 'POST',
        body: JSON.stringify({ phone: pairPhone }),
      });
      setPairingCode(res.pairing_code);
    } catch (err) {
      setPairError(err instanceof Error ? err.message : 'Failed requesting pairing code');
    } finally {
      setPairingBusy(false);
    }
  }

  async function handleTestSend(e: FormEvent) {
    e.preventDefault();
    setFeedback(null);
    setSending(true);
    try {
      await apiRequest('/api/whatsapp/test-send', {
        method: 'POST',
        body: JSON.stringify({ phone: testPhone, message: testMessage }),
      });
      setFeedback('Test WhatsApp message sent.');
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : 'Failed to send');
    } finally {
      setSending(false);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
            Connect WhatsApp
          </h1>
          <p className="muted" style={{ margin: '6px 0 0', fontSize: 14 }}>
            Link via QR code or 8-digit phone pairing code. Session persists across restarts with a 12s send guard.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn" onClick={handleResetSession}>
            <RotateCcw size={15} /> Reset Session / New QR
          </button>
          <button className="btn" onClick={refresh}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </header>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 }}>
        <section className="card" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', gap: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Smartphone size={20} style={{ color: 'var(--accent)' }} />
            <span style={{ fontWeight: 600 }}>Session Status:</span>
            <span className={`badge ${status?.ready ? 'badge-ok' : 'badge-warn'}`}>
              {status?.ready ? 'Connected' : status?.status || 'Checking'}
            </span>
          </div>

          {status?.ready ? (
            <div style={{ padding: 28 }}>
              <CheckCircle2 size={54} style={{ color: 'var(--ok)', marginBottom: 12 }} />
              <div style={{ fontSize: 18, fontWeight: 600 }}>WhatsApp is Connected</div>
              <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>
                Outbound rate guard: 1 message every {((status.rate_limit_ms || 12000) / 1000).toFixed(0)}s.
              </div>
            </div>
          ) : (
            <>
              {qr?.qr_data_url ? (
                <div>
                  <img
                    src={qr.qr_data_url}
                    alt="WhatsApp QR Code"
                    style={{
                      width: 240,
                      height: 240,
                      borderRadius: 14,
                      background: '#fff',
                      padding: 10,
                    }}
                  />
                  <div className="muted" style={{ fontSize: 13, marginTop: 10 }}>
                    WhatsApp → Settings → Linked Devices → Link a Device
                  </div>
                </div>
              ) : (
                <div className="muted" style={{ padding: 24 }}>
                  {status?.error ? `Note: ${status.error}` : 'Waiting for QR code...'}
                </div>
              )}

              <div style={{ width: '100%', paddingTop: 16, borderTop: '1px solid var(--border)', textAlign: 'left' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8, fontSize: 13, fontWeight: 600 }}>
                  <KeyRound size={15} style={{ color: 'var(--accent)' }} />
                  Alternative: Link with 8-Digit Phone Code (Recommended on Cloud)
                </div>
                <form onSubmit={handlePairingCode} style={{ display: 'flex', gap: 8 }}>
                  <input
                    className="input mono"
                    placeholder="919876543210"
                    value={pairPhone}
                    onChange={(e) => setPairPhone(e.target.value)}
                    required
                  />
                  <button className="btn btn-primary" type="submit" disabled={pairingBusy}>
                    {pairingBusy ? '...' : 'Get Code'}
                  </button>
                </form>
                {pairingCode && (
                  <div style={{ marginTop: 12, padding: 12, borderRadius: 10, background: 'var(--accent-soft)', textAlign: 'center' }}>
                    <div className="muted" style={{ fontSize: 12 }}>
                      WhatsApp → Linked Devices → Link a Device → Link with phone number instead:
                    </div>
                    <div className="mono" style={{ fontSize: 26, fontWeight: 700, color: 'var(--accent)', letterSpacing: '0.12em', marginTop: 4 }}>
                      {pairingCode}
                    </div>
                  </div>
                )}
                {pairError && (
                  <div style={{ marginTop: 8, fontSize: 12, color: 'var(--danger)' }}>{pairError}</div>
                )}
              </div>
            </>
          )}
        </section>

        <section className="card">
          <h2 className="display-heading" style={{ fontSize: 22, margin: '0 0 14px' }}>
            Send Test Message
          </h2>
          <form onSubmit={handleTestSend} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div>
              <label className="label">Phone Number</label>
              <input
                className="input mono"
                required
                placeholder="+919876543210"
                value={testPhone}
                onChange={(e) => setTestPhone(e.target.value)}
              />
            </div>
            <div>
              <label className="label">Message</label>
              <textarea
                className="textarea"
                rows={4}
                required
                value={testMessage}
                onChange={(e) => setTestMessage(e.target.value)}
              />
            </div>
            {feedback && (
              <div className="muted" style={{ fontSize: 13, color: 'var(--accent)' }}>
                {feedback}
              </div>
            )}
            <button className="btn btn-primary" type="submit" disabled={!status?.ready || sending}>
              <Send size={14} /> {sending ? 'Sending...' : 'Send Test WhatsApp'}
            </button>
          </form>
        </section>
      </div>
    </div>
  );
}
