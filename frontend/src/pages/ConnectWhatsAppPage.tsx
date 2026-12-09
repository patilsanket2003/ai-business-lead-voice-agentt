import { FormEvent, useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, Send, Smartphone } from 'lucide-react';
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
      }
    } catch (err) {
      setStatus({ status: 'unreachable', ready: false, error: err instanceof Error ? err.message : 'Error' });
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 4000);
    return () => clearInterval(timer);
  }, [refresh]);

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
            Scan once with WhatsApp Linked Devices. Session persists across container restarts and rate-limits sends.
          </p>
        </div>
        <button className="btn" onClick={refresh}>
          <RefreshCw size={15} /> Refresh Status
        </button>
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
              <div style={{ fontSize: 18, fontWeight: 600 }}>WhatsApp Web is Active</div>
              <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>
                Outbound rate guard: 1 message every {((status.rate_limit_ms || 12000) / 1000).toFixed(0)}s.
              </div>
            </div>
          ) : qr?.qr_data_url ? (
            <div>
              <img
                src={qr.qr_data_url}
                alt="WhatsApp QR Code"
                style={{
                  width: 260,
                  height: 260,
                  borderRadius: 14,
                  background: '#fff',
                  padding: 10,
                }}
              />
              <div className="muted" style={{ fontSize: 13, marginTop: 12 }}>
                WhatsApp → Settings → Linked Devices → Link a Device
              </div>
            </div>
          ) : (
            <div className="muted" style={{ padding: 36 }}>
              {status?.error
                ? `Service note: ${status.error}`
                : 'Waiting for QR code from WhatsApp Web container...'}
            </div>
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

