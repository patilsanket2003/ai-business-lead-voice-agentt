import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Pause, Play, Square } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiRequest } from '../lib/api';
import { BatchRecord, CallRecord } from '../lib/types';

interface BatchDetailResponse {
  batch: BatchRecord;
  calls: CallRecord[];
  counters: {
    total: number;
    queued: number;
    dialing: number;
    in_progress: number;
    completed: number;
    failed: number;
    connected: number;
    interested: number;
  };
}

export function LiveRunPage() {
  const { batchId } = useParams();
  const navigate = useNavigate();
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [detail, setDetail] = useState<BatchDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState(false);

  const loadBatch = useCallback(async (id: string) => {
    try {
      const data = await apiRequest<BatchDetailResponse>(`/api/batches/${id}`);
      setDetail(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load batch');
    }
  }, []);

  useEffect(() => {
    apiRequest<{ batches: BatchRecord[] }>('/api/batches')
      .then((res) => {
        setBatches(res.batches);
        if (!batchId && res.batches.length > 0) {
          navigate(`/run/${res.batches[0].id}`, { replace: true });
        }
      })
      .catch(() => {});
  }, [batchId, navigate]);

  useEffect(() => {
    if (!batchId) return;
    loadBatch(batchId);
    const interval = setInterval(() => loadBatch(batchId), 3000);
    return () => clearInterval(interval);
  }, [batchId, loadBatch]);

  async function controlBatch(action: 'pause' | 'resume' | 'stop') {
    if (!batchId) return;
    setBusyAction(true);
    try {
      await apiRequest(`/api/batches/${batchId}/${action}`, { method: 'POST' });
      await loadBatch(batchId);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to ${action} batch`);
    } finally {
      setBusyAction(false);
    }
  }

  if (!batchId && batches.length === 0) {
    return (
      <div className="card">
        <h1 className="display-heading" style={{ fontSize: 30, margin: '0 0 8px' }}>
          Live Run
        </h1>
        <p className="muted">No batches created yet. Start a batch from the Batch Sheet first.</p>
        <Link to="/batch" className="btn btn-primary" style={{ marginTop: 12 }}>
          Go to Batch Sheet
        </Link>
      </div>
    );
  }

  const counters = detail?.counters;
  const batch = detail?.batch;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <header
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: 16,
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
              {batch?.name || 'Live Batch Run'}
            </h1>
            {batch && <StatusBadge value={batch.status} />}
          </div>
          <p className="muted" style={{ margin: '4px 0 0', fontSize: 13 }}>
            Polling live call states every 3 seconds · Enforces max concurrency & Do Not Call guard
          </p>
        </div>

        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {batches.length > 1 && (
            <select
              className="select"
              style={{ width: 220 }}
              value={batchId || ''}
              onChange={(e) => navigate(`/run/${e.target.value}`)}
            >
              {batches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name} ({b.status})
                </option>
              ))}
            </select>
          )}

          {batch?.status === 'paused' ? (
            <button className="btn btn-primary" disabled={busyAction} onClick={() => controlBatch('resume')}>
              <Play size={15} /> Resume
            </button>
          ) : (
            <button
              className="btn"
              disabled={busyAction || batch?.status === 'stopped' || batch?.status === 'completed'}
              onClick={() => controlBatch('pause')}
            >
              <Pause size={15} /> Pause
            </button>
          )}

          <button
            className="btn btn-danger"
            disabled={busyAction || batch?.status === 'stopped' || batch?.status === 'completed'}
            onClick={() => controlBatch('stop')}
          >
            <Square size={14} /> Stop Batch
          </button>
        </div>
      </header>

      {counters && (
        <section className="stat-grid">
          <div className="card">
            <div className="label">Total</div>
            <div className="mono" style={{ fontSize: 28, fontWeight: 600 }}>{counters.total}</div>
          </div>
          <div className="card">
            <div className="label">Completed</div>
            <div className="mono" style={{ fontSize: 28, fontWeight: 600 }}>{counters.completed}</div>
          </div>
          <div className="card">
            <div className="label">Connected</div>
            <div className="mono" style={{ fontSize: 28, fontWeight: 600, color: 'var(--info)' }}>
              {counters.connected}
            </div>
          </div>
          <div className="card">
            <div className="label">Interested</div>
            <div className="mono" style={{ fontSize: 28, fontWeight: 600, color: 'var(--ok)' }}>
              {counters.interested}
            </div>
          </div>
          <div className="card">
            <div className="label">Failed</div>
            <div className="mono" style={{ fontSize: 28, fontWeight: 600, color: 'var(--danger)' }}>
              {counters.failed}
            </div>
          </div>
        </section>
      )}

      {error && (
        <div className="card" style={{ color: 'var(--danger)' }}>
          {error}
        </div>
      )}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Lead</th>
              <th>Phone</th>
              <th>Company</th>
              <th>Call Status</th>
              <th>Outcome</th>
              <th>Duration</th>
              <th>Note</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {(detail?.calls || []).map((c) => (
              <tr key={c.id}>
                <td style={{ fontWeight: 500 }}>{c.lead?.name || '—'}</td>
                <td className="mono">{c.lead?.phone || '—'}</td>
                <td>{c.lead?.company || '—'}</td>
                <td><StatusBadge value={c.status} /></td>
                <td>{c.outcome ? <StatusBadge value={c.outcome} /> : '—'}</td>
                <td className="mono">{c.duration_seconds != null ? `${c.duration_seconds}s` : '—'}</td>
                <td className="muted" style={{ maxWidth: 260 }}>{c.outcome_note || c.error || '—'}</td>
                <td>
                  <Link to={`/calls/${c.id}`} style={{ color: 'var(--accent)', fontSize: 13 }}>
                    Inspect →
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

