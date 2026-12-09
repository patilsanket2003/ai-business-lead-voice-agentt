import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, ArrowUpRight, MessageSquare, PhoneCall, Sparkles } from 'lucide-react';
import { apiRequest } from '../lib/api';
import { AppSettings } from '../lib/types';

interface DashboardStats {
  today: { total: number; connected: number; interested: number };
  active_batch: { id: string; name: string; status: string; total_leads: number } | null;
  pending_approvals: number;
}

interface HomePageProps {
  settings: AppSettings;
}

export function HomePage({ settings }: HomePageProps) {
  const [now, setNow] = useState(new Date());
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [waReady, setWaReady] = useState<boolean | null>(null);

  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    apiRequest<DashboardStats>('/api/dashboard/stats')
      .then(setStats)
      .catch(() => {});
    apiRequest<{ ready: boolean }>('/api/whatsapp/status')
      .then((d) => setWaReady(Boolean(d.ready)))
      .catch(() => setWaReady(false));
  }, []);

  const dateText = now.toLocaleDateString('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
  const timeText = now.toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 28 }}>
      <header
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'flex-end',
          gap: 16,
          paddingBottom: 24,
          borderBottom: '1px solid var(--border)',
        }}
      >
        <div>
          <div className="badge badge-accent" style={{ marginBottom: 12 }}>
            <Sparkles size={12} />
            AI Voice Agent: {settings.agent_name}
          </div>
          <h1 className="display-heading" style={{ fontSize: 42, margin: 0, lineHeight: 1.08 }}>
            {settings.company_name}
          </h1>
          <p className="muted" style={{ margin: '8px 0 0', fontSize: 15 }}>
            Outreach command center — Hindi, English & regional Indian languages via Sarvam.
          </p>
        </div>

        <div style={{ textAlign: 'right' }}>
          <div className="mono" style={{ fontSize: 28, fontWeight: 500, color: 'var(--accent)' }}>
            {timeText}
          </div>
          <div style={{ fontSize: 13, color: 'var(--text-muted)', marginTop: 4 }}>{dateText}</div>
        </div>
      </header>

      <section
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))',
          gap: 20,
        }}
      >
        <Link
          to="/batch"
          className="card"
          style={{
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            minHeight: 185,
            borderColor: 'rgba(212, 168, 83, 0.35)',
            background:
              'linear-gradient(145deg, rgba(212,168,83,0.12) 0%, rgba(17,17,20,1) 70%)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div
              style={{
                width: 44,
                height: 44,
                borderRadius: 12,
                background: 'var(--accent)',
                color: '#09090b',
                display: 'grid',
                placeItems: 'center',
              }}
            >
              <PhoneCall size={20} />
            </div>
            <ArrowUpRight size={20} style={{ color: 'var(--accent)' }} />
          </div>
          <div>
            <h2 className="display-heading" style={{ fontSize: 28, margin: '18px 0 6px' }}>
              Start Batch
            </h2>
            <p className="muted" style={{ margin: 0, fontSize: 14 }}>
              Paste from Excel/Sheets or upload CSV, XLSX, PDF, validate numbers & launch calls.
            </p>
          </div>
        </Link>

        <Link
          to="/whatsapp"
          className="card"
          style={{
            display: 'flex',
            flexDirection: 'column',
            justifyContent: 'space-between',
            minHeight: 185,
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div
              style={{
                width: 44,
                height: 44,
                borderRadius: 12,
                background: 'rgba(255,255,255,0.06)',
                border: '1px solid var(--border-strong)',
                display: 'grid',
                placeItems: 'center',
              }}
            >
              <MessageSquare size={20} />
            </div>
            <span className={`badge ${waReady ? 'badge-ok' : 'badge-warn'}`}>
              {waReady === null ? 'Checking...' : waReady ? 'Connected' : 'Scan QR'}
            </span>
          </div>
          <div>
            <h2 className="display-heading" style={{ fontSize: 28, margin: '18px 0 6px' }}>
              Connect WhatsApp
            </h2>
            <p className="muted" style={{ margin: 0, fontSize: 14 }}>
              Link your WhatsApp Web session via QR code for automated post-call follow-ups.
            </p>
          </div>
        </Link>
      </section>

      <section className="stat-grid">
        <div className="card">
          <div className="label">Calls Today</div>
          <div className="mono" style={{ fontSize: 32, fontWeight: 600 }}>
            {stats?.today.total ?? '—'}
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            Daily cap: {settings.daily_call_cap}
          </div>
        </div>
        <div className="card">
          <div className="label">Connected Today</div>
          <div className="mono" style={{ fontSize: 32, fontWeight: 600, color: 'var(--info)' }}>
            {stats?.today.connected ?? '—'}
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            Max concurrency: {settings.max_concurrent_calls}
          </div>
        </div>
        <div className="card">
          <div className="label">Interested Today</div>
          <div className="mono" style={{ fontSize: 32, fontWeight: 600, color: 'var(--ok)' }}>
            {stats?.today.interested ?? '—'}
          </div>
          <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
            Follow-up mode: {settings.followup_mode}
          </div>
        </div>
        <div className="card">
          <div className="label">Pending Approvals</div>
          <div className="mono" style={{ fontSize: 32, fontWeight: 600, color: 'var(--warn)' }}>
            {stats?.pending_approvals ?? '—'}
          </div>
          <div style={{ marginTop: 6 }}>
            <Link to="/history?tab=approvals" style={{ fontSize: 12, color: 'var(--accent)' }}>
              Review drafts →
            </Link>
          </div>
        </div>
      </section>

      {stats?.active_batch && (
        <div
          className="card"
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 16,
            borderColor: 'rgba(52, 211, 153, 0.35)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Activity size={20} style={{ color: 'var(--ok)' }} />
            <div>
              <div style={{ fontWeight: 600 }}>Active Batch: {stats.active_batch.name}</div>
              <div className="muted" style={{ fontSize: 13 }}>
                Status: {stats.active_batch.status} · {stats.active_batch.total_leads} leads
              </div>
            </div>
          </div>
          <Link to={`/run/${stats.active_batch.id}`} className="btn btn-primary">
            Open Live Run
          </Link>
        </div>
      )}
    </div>
  );
}

