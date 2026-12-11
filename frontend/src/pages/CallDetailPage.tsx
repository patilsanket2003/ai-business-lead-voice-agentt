import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Download, RefreshCw, Volume2 } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiRequest } from '../lib/api';
import { CallRecord, FollowupRecord, LeadRecord } from '../lib/types';

interface CallProfileResponse {
  call: CallRecord;
  lead: LeadRecord;
  signed_recording_url: string | null;
  stream_recording_url?: string | null;
  followups: FollowupRecord[];
}

export function CallDetailPage() {
  const { callId } = useParams();
  const [data, setData] = useState<CallProfileResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncingRec, setSyncingRec] = useState(false);

  useEffect(() => {
    if (!callId) return;
    apiRequest<CallProfileResponse>(`/api/calls/${callId}`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load call'));
  }, [callId]);

  async function handleSyncRecording() {
    if (!callId) return;
    setSyncingRec(true);
    setError(null);
    try {
      const res = await apiRequest<{
        call: CallRecord;
        signed_recording_url: string | null;
        stream_recording_url?: string | null;
      }>(`/api/calls/${callId}/sync-recording`, { method: 'POST' });
      setData((prev) =>
        prev
          ? {
              ...prev,
              call: res.call,
              signed_recording_url: res.signed_recording_url,
              stream_recording_url: res.stream_recording_url,
            }
          : prev,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed syncing recording');
    } finally {
      setSyncingRec(false);
    }
  }

  if (error) {
    return (
      <div className="card" style={{ color: 'var(--danger)' }}>
        {error}
      </div>
    );
  }

  if (!data) {
    return <div className="card muted">Loading call profile...</div>;
  }

  const { call, lead, signed_recording_url, stream_recording_url, followups } = data;
  const playableUrl = stream_recording_url || signed_recording_url;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <div>
        <Link
          to="/history"
          style={{ fontSize: 13, color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', gap: 6 }}
        >
          <ArrowLeft size={14} /> Back to History
        </Link>
      </div>

      <header className="card" style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 20 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
              {lead.name || 'Unknown Lead'}
            </h1>
            <StatusBadge value={call.outcome || call.status} />
          </div>
          <div className="mono muted" style={{ marginTop: 6, fontSize: 14 }}>
            {lead.phone} {lead.email ? `· ${lead.email}` : ''}
          </div>
          <div className="muted" style={{ marginTop: 6, fontSize: 14 }}>
            {[lead.position, lead.company, lead.location].filter(Boolean).join(' · ') || 'No company details'}
          </div>
          {call.outcome_note && (
            <div style={{ marginTop: 12, fontSize: 14 }}>
              <strong>Note:</strong> {call.outcome_note}
            </div>
          )}
        </div>

        <div style={{ textAlign: 'right' }}>
          <div className="label">Duration</div>
          <div className="mono" style={{ fontSize: 22 }}>
            {call.duration_seconds != null ? `${call.duration_seconds}s` : '—'}
          </div>
          {call.callback_at && (
            <div style={{ marginTop: 8, fontSize: 12, color: 'var(--accent)' }}>
              Callback: {new Date(call.callback_at).toLocaleString('en-IN')}
            </div>
          )}
        </div>
      </header>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 }}>
        <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Volume2 size={18} style={{ color: 'var(--accent)' }} />
              <h2 className="display-heading" style={{ fontSize: 22, margin: 0 }}>
                Call Recording
              </h2>
            </div>
            {playableUrl && (
              <a
                href={playableUrl}
                download={`call-${call.id}.wav`}
                className="btn"
                style={{ padding: '6px 12px', fontSize: 12 }}
              >
                <Download size={13} /> Download Audio
              </a>
            )}
          </div>

          {playableUrl ? (
            <audio controls preload="metadata" src={playableUrl} style={{ width: '100%' }} />
          ) : (
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <span className="muted" style={{ fontSize: 14 }}>
                No recording stored yet for this call.
              </span>
              {call.provider_call_id && (
                <button className="btn" disabled={syncingRec} onClick={handleSyncRecording}>
                  <RefreshCw size={14} /> {syncingRec ? 'Fetching...' : 'Fetch from Sarvam'}
                </button>
              )}
            </div>
          )}

          <div style={{ marginTop: 12, paddingTop: 16, borderTop: '1px solid var(--border)' }}>
            <h3 style={{ fontSize: 14, margin: '0 0 10px' }}>Follow-up Log</h3>
            {followups.length === 0 ? (
              <div className="muted" style={{ fontSize: 13 }}>No follow-ups triggered yet.</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {followups.map((f) => (
                  <div key={f.id} className="card-elevated" style={{ padding: 12 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                      <span className="badge badge-accent">{f.channel}</span>
                      <StatusBadge value={f.status} />
                    </div>
                    {f.subject && <div style={{ fontWeight: 500, fontSize: 13 }}>{f.subject}</div>}
                    <div className="muted" style={{ fontSize: 12, whiteSpace: 'pre-wrap', marginTop: 4 }}>
                      {f.body}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <h2 className="display-heading" style={{ fontSize: 22, margin: 0 }}>
            Transcript
          </h2>
          {call.transcript_json && call.transcript_json.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 520, overflowY: 'auto' }}>
              {call.transcript_json.map((t, i) => {
                const isAgent = t.role === 'agent' || t.role === 'assistant';
                return (
                  <div
                    key={i}
                    style={{
                      padding: '10px 14px',
                      borderRadius: 10,
                      background: isAgent ? 'rgba(212,168,83,0.08)' : 'rgba(255,255,255,0.04)',
                      border: '1px solid var(--border)',
                    }}
                  >
                    <div
                      style={{
                        fontSize: 11,
                        textTransform: 'uppercase',
                        color: isAgent ? 'var(--accent)' : 'var(--info)',
                        marginBottom: 4,
                      }}
                    >
                      {isAgent ? 'Zodiac AI Agent' : 'Lead'}
                    </div>
                    <div style={{ fontSize: 14, lineHeight: 1.5 }}>{t.text}</div>
                  </div>
                );
              })}
            </div>
          ) : call.transcript ? (
            <pre style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', margin: 0, fontSize: 14 }}>
              {call.transcript}
            </pre>
          ) : (
            <div className="muted" style={{ fontSize: 14 }}>
              No transcript available for this call.
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
