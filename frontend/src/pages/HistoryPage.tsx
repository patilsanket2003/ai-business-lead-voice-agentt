import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Check, Download, RefreshCw, Search, Users, X } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { apiDownload, apiRequest } from '../lib/api';
import { AppUser, CallRecord, EmployeeActivitySummary, FollowupRecord } from '../lib/types';

const OUTCOME_CATEGORIES = [
  { key: 'all', label: 'All Calls' },
  { key: 'interested', label: 'Interested' },
  { key: 'not_interested', label: 'Not Interested' },
  { key: 'connected', label: 'Connected' },
  { key: 'not_connected', label: 'Not Connected' },
  { key: 'do_not_call', label: 'Do Not Call' },
  { key: 'technical_glitch', label: 'Technical Glitch' },
  { key: 'callback_scheduled', label: 'Callback Scheduled' },
  { key: 'other', label: 'Other' },
];

interface HistoryResponse {
  overall_count: number;
  today_count: number;
  category_counts: Record<string, number>;
  items: CallRecord[];
}

interface MasterLeadRow {
  id: string;
  owner_id?: string;
  owner_name?: string;
  name: string;
  phone: string;
  email: string;
  company: string;
  location: string;
  short_status: string;
  raw_outcome: string;
  callback_at: string;
  do_not_call: boolean;
}

interface HistoryPageProps {
  user: AppUser;
}

export function HistoryPage({ user }: HistoryPageProps) {
  const isAdmin = user.role === 'admin';
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get('tab') as 'calls' | 'master' | 'approvals' | 'employees' | null;
  const initialTab =
    rawTab && (rawTab !== 'employees' || isAdmin) ? rawTab : 'calls';
  const [tab, setTab] = useState<'calls' | 'master' | 'approvals' | 'employees'>(initialTab);

  const [selectedOutcome, setSelectedOutcome] = useState('all');
  const [selectedOwnerId, setSelectedOwnerId] = useState(searchParams.get('owner_id') || '');
  const [search, setSearch] = useState('');
  const [dateStr, setDateStr] = useState('');
  const [history, setHistory] = useState<HistoryResponse | null>(null);
  const [masterLeads, setMasterLeads] = useState<MasterLeadRow[]>([]);
  const [followups, setFollowups] = useState<FollowupRecord[]>([]);
  const [employees, setEmployees] = useState<EmployeeActivitySummary[]>([]);
  const [editingFollowups, setEditingFollowups] = useState<Record<string, { subject: string; body: string }>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [syncingAll, setSyncingAll] = useState(false);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadEmployees = useCallback(async () => {
    if (!isAdmin) return;
    const res = await apiRequest<{ employees: EmployeeActivitySummary[] }>('/api/admin/employee-activity');
    setEmployees(res.employees);
  }, [isAdmin]);

  const loadHistory = useCallback(async () => {
    const qs = new URLSearchParams();
    if (selectedOutcome !== 'all') qs.set('outcome', selectedOutcome);
    if (search.trim()) qs.set('search', search.trim());
    if (dateStr) qs.set('date_str', dateStr);
    if (isAdmin && selectedOwnerId) qs.set('owner_id', selectedOwnerId);
    const data = await apiRequest<HistoryResponse>(`/api/history?${qs.toString()}`);
    setHistory(data);
  }, [selectedOutcome, search, dateStr, isAdmin, selectedOwnerId]);

  const loadMaster = useCallback(async () => {
    const qs = new URLSearchParams();
    if (isAdmin && selectedOwnerId) qs.set('owner_id', selectedOwnerId);
    const data = await apiRequest<{ leads: MasterLeadRow[] }>(`/api/master-leads?${qs.toString()}`);
    setMasterLeads(data.leads);
  }, [isAdmin, selectedOwnerId]);

  const loadFollowups = useCallback(async () => {
    const qs = new URLSearchParams();
    if (isAdmin && selectedOwnerId) qs.set('owner_id', selectedOwnerId);
    const data = await apiRequest<{ followups: FollowupRecord[] }>(`/api/followups?${qs.toString()}`);
    setFollowups(data.followups);
    const map: Record<string, { subject: string; body: string }> = {};
    for (const f of data.followups) {
      map[f.id] = { subject: f.subject || '', body: f.body || '' };
    }
    setEditingFollowups(map);
  }, [isAdmin, selectedOwnerId]);

  useEffect(() => {
    loadHistory().catch((e) => setError(e.message));
  }, [loadHistory]);

  useEffect(() => {
    if (isAdmin) {
      loadEmployees().catch(() => {});
    }
  }, [isAdmin, loadEmployees]);

  useEffect(() => {
    if (tab === 'master') loadMaster().catch((e) => setError(e.message));
    if (tab === 'approvals') loadFollowups().catch((e) => setError(e.message));
    if (tab === 'employees' && isAdmin) loadEmployees().catch((e) => setError(e.message));
  }, [tab, isAdmin, loadMaster, loadFollowups, loadEmployees]);

  function switchTab(next: 'calls' | 'master' | 'approvals' | 'employees') {
    setTab(next);
    const nextParams: Record<string, string> = { tab: next };
    if (isAdmin && selectedOwnerId) nextParams.owner_id = selectedOwnerId;
    setSearchParams(nextParams);
  }

  function inspectEmployeeProfile(ownerId: string) {
    setSelectedOwnerId(ownerId);
    setTab('calls');
    setSearchParams({ tab: 'calls', owner_id: ownerId });
  }

  async function handleSyncMissingRecordings() {
    setSyncingAll(true);
    setSyncNotice(null);
    setError(null);
    try {
      const res = await apiRequest<{ synced_count: number }>('/api/calls/sync-missing-recordings', {
        method: 'POST',
      });
      setSyncNotice(`Synced ${res.synced_count} missing recording(s) from Sarvam into storage.`);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed syncing recordings');
    } finally {
      setSyncingAll(false);
    }
  }

  async function handleFollowupAction(id: string, action: 'approve' | 'reject' | 'retry') {
    setBusyId(id);
    setError(null);
    try {
      const draft = editingFollowups[id];
      await apiRequest(`/api/followups/${id}/${action}`, {
        method: 'POST',
        body:
          action === 'approve' && draft
            ? JSON.stringify({ subject: draft.subject, body: draft.body })
            : undefined,
      });
      await loadFollowups();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setBusyId(null);
    }
  }

  const exportSuffix = isAdmin && selectedOwnerId ? `?owner_id=${encodeURIComponent(selectedOwnerId)}` : '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <header style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
        <div>
          <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
            {isAdmin ? 'History & Team Activity' : 'My History & Leads'}
          </h1>
          <p className="muted" style={{ margin: '6px 0 0', fontSize: 14 }}>
            Today: <strong className="mono">{history?.today_count ?? 0}</strong> calls · Overall:{' '}
            <strong className="mono">{history?.overall_count ?? 0}</strong> calls
          </p>
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            className={`btn ${tab === 'calls' ? 'btn-primary' : ''}`}
            onClick={() => switchTab('calls')}
          >
            Call History
          </button>
          <button
            className={`btn ${tab === 'master' ? 'btn-primary' : ''}`}
            onClick={() => switchTab('master')}
          >
            Master Leads Sheet
          </button>
          <button
            className={`btn ${tab === 'approvals' ? 'btn-primary' : ''}`}
            onClick={() => switchTab('approvals')}
          >
            Follow-ups Queue
          </button>
          {isAdmin && (
            <button
              className={`btn ${tab === 'employees' ? 'btn-primary' : ''}`}
              onClick={() => switchTab('employees')}
            >
              <Users size={15} /> Employee History
            </button>
          )}
        </div>
      </header>

      {isAdmin && tab !== 'employees' && employees.length > 0 && (
        <div
          className="card-elevated"
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            padding: '12px 16px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Users size={16} style={{ color: 'var(--accent)' }} />
            <span style={{ fontSize: 13, fontWeight: 500 }}>Filter by Profile:</span>
            <select
              className="select"
              style={{ width: 250, padding: '7px 12px' }}
              value={selectedOwnerId}
              onChange={(e) => setSelectedOwnerId(e.target.value)}
            >
              <option value="">All Team (Admin + Employees)</option>
              {employees.map((emp) => (
                <option key={emp.user_id} value={emp.user_id}>
                  {emp.full_name} ({emp.role}) — {emp.calls_total} calls
                </option>
              ))}
            </select>
          </div>

          <button className="btn" onClick={handleSyncMissingRecordings} disabled={syncingAll}>
            <RefreshCw size={14} /> {syncingAll ? 'Syncing Recordings...' : 'Sync Missing Recordings'}
          </button>
        </div>
      )}

      {!isAdmin && tab === 'calls' && (
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn" onClick={handleSyncMissingRecordings} disabled={syncingAll}>
            <RefreshCw size={14} /> {syncingAll ? 'Syncing Recordings...' : 'Sync Missing Recordings'}
          </button>
        </div>
      )}

      {syncNotice && (
        <div className="card" style={{ color: 'var(--ok)', padding: 12, borderColor: 'rgba(52,211,153,0.35)' }}>
          {syncNotice}
        </div>
      )}

      {error && (
        <div className="card" style={{ color: 'var(--danger)', padding: 14 }}>
          {error}
        </div>
      )}

      {tab === 'employees' && isAdmin && (
        <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 18 }}>
          {employees.map((emp) => (
            <div key={emp.user_id} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
                <div>
                  <div style={{ fontSize: 18, fontWeight: 600 }}>{emp.full_name}</div>
                  <div className="muted" style={{ fontSize: 12 }}>{emp.email || emp.user_id}</div>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <span className="badge badge-accent">{emp.role}</span>
                  <span className={`badge ${emp.active ? 'badge-ok' : 'badge-danger'}`}>
                    {emp.active ? 'Active' : 'Inactive'}
                  </span>
                </div>
              </div>

              <div className="stat-grid" style={{ gridTemplateColumns: 'repeat(3, 1fr)', gap: 10 }}>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Batches</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600 }}>{emp.batches_count}</div>
                </div>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Total Calls</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600 }}>{emp.calls_total}</div>
                </div>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Connected</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600, color: 'var(--info)' }}>
                    {emp.connected}
                  </div>
                </div>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Interested</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600, color: 'var(--ok)' }}>
                    {emp.interested}
                  </div>
                </div>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Callbacks</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600, color: 'var(--accent)' }}>
                    {emp.callback_scheduled}
                  </div>
                </div>
                <div className="card-elevated" style={{ padding: 10 }}>
                  <div className="label" style={{ fontSize: 10 }}>Follow-ups</div>
                  <div className="mono" style={{ fontSize: 20, fontWeight: 600 }}>
                    {emp.followups_sent}
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 4 }}>
                <span className="muted" style={{ fontSize: 12 }}>
                  Last activity: {emp.last_call_at ? new Date(emp.last_call_at).toLocaleString('en-IN') : 'None yet'}
                </span>
                <button
                  className="btn btn-primary"
                  style={{ padding: '7px 14px', fontSize: 13 }}
                  onClick={() => inspectEmployeeProfile(emp.user_id)}
                >
                  View History →
                </button>
              </div>
            </div>
          ))}
        </section>
      )}

      {tab === 'calls' && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {OUTCOME_CATEGORIES.map((cat) => {
              const count =
                cat.key === 'all'
                  ? history?.overall_count ?? 0
                  : history?.category_counts?.[cat.key] ?? 0;
              const active = selectedOutcome === cat.key;
              return (
                <button
                  key={cat.key}
                  className={`btn ${active ? 'btn-primary' : ''}`}
                  style={{ padding: '7px 14px', fontSize: 13 }}
                  onClick={() => setSelectedOutcome(cat.key)}
                >
                  <span>{cat.label}</span>
                  <span className="mono" style={{ opacity: 0.8 }}>({count})</span>
                </button>
              );
            })}
          </div>

          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
            <div style={{ position: 'relative', flex: 1, minWidth: 220 }}>
              <Search
                size={15}
                style={{ position: 'absolute', left: 12, top: 13, color: 'var(--text-muted)' }}
              />
              <input
                className="input"
                style={{ paddingLeft: 36 }}
                placeholder="Search by name, phone, company, location, or note..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <input
              type="date"
              className="input"
              style={{ width: 180 }}
              value={dateStr}
              onChange={(e) => setDateStr(e.target.value)}
            />
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Phone</th>
                  <th>Company</th>
                  <th>Position</th>
                  <th>Location</th>
                  {isAdmin && <th>Owner</th>}
                  <th>Outcome</th>
                  <th>Note</th>
                  <th>Duration</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {(history?.items || []).map((item) => (
                  <tr key={item.id}>
                    <td style={{ fontWeight: 500 }}>{item.lead?.name || '—'}</td>
                    <td className="mono">{item.lead?.phone || '—'}</td>
                    <td>{item.lead?.company || '—'}</td>
                    <td>{item.lead?.position || '—'}</td>
                    <td>{item.lead?.location || '—'}</td>
                    {isAdmin && (
                      <td className="muted">{item.owner_name || '—'}</td>
                    )}
                    <td><StatusBadge value={item.outcome || item.status} /></td>
                    <td className="muted" style={{ maxWidth: 240 }}>
                      {item.outcome_note || item.error || '—'}
                    </td>
                    <td className="mono">
                      {item.duration_seconds != null ? `${item.duration_seconds}s` : '—'}
                    </td>
                    <td>
                      <Link to={`/calls/${item.id}`} style={{ color: 'var(--accent)', fontSize: 13 }}>
                        Open Profile →
                      </Link>
                    </td>
                  </tr>
                ))}
                {(history?.items || []).length === 0 && (
                  <tr>
                    <td colSpan={isAdmin ? 10 : 9} className="muted" style={{ textAlign: 'center', padding: 32 }}>
                      No calls match this filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === 'master' && (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div className="muted" style={{ fontSize: 14 }}>
              Showing {masterLeads.length} leads.
            </div>
            <div style={{ display: 'flex', gap: 10 }}>
              <button
                className="btn"
                onClick={() => apiDownload(`/api/master-leads/export/csv${exportSuffix}`, 'zodiac-master-leads.csv')}
              >
                <Download size={15} /> Download CSV
              </button>
              <button
                className="btn btn-primary"
                onClick={() => apiDownload(`/api/master-leads/export/pdf${exportSuffix}`, 'zodiac-master-leads.pdf')}
              >
                <Download size={15} /> Download PDF
              </button>
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Number</th>
                  <th>Email</th>
                  <th>Company</th>
                  <th>Location</th>
                  {isAdmin && <th>Owner</th>}
                  <th>Status</th>
                  <th>Callback Time</th>
                </tr>
              </thead>
              <tbody>
                {masterLeads.map((ld) => (
                  <tr key={ld.id}>
                    <td style={{ fontWeight: 500 }}>{ld.name || '—'}</td>
                    <td className="mono">{ld.phone}</td>
                    <td>{ld.email || '—'}</td>
                    <td>{ld.company || '—'}</td>
                    <td>{ld.location || '—'}</td>
                    {isAdmin && <td className="muted">{ld.owner_name || '—'}</td>}
                    <td><StatusBadge value={ld.raw_outcome} /></td>
                    <td className="mono">
                      {ld.callback_at ? new Date(ld.callback_at).toLocaleString('en-IN') : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === 'approvals' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {followups.length === 0 && (
            <div className="card muted">No follow-up records yet.</div>
          )}
          {followups.map((f) => {
            const draft = editingFollowups[f.id] || { subject: f.subject || '', body: f.body || '' };
            const isEditable = f.status === 'pending_approval';
            return (
              <div key={f.id} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <strong>{f.lead?.name || 'Lead'}</strong>
                    <span className="mono muted">{f.channel === 'email' ? f.lead?.email : f.lead?.phone}</span>
                    <span className="badge badge-accent">{f.channel}</span>
                    <StatusBadge value={f.status} />
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    Attempts: {f.attempts} {f.error ? `· Error: ${f.error}` : ''}
                  </div>
                </div>

                {f.channel === 'email' && (
                  <div>
                    <label className="label">Subject</label>
                    <input
                      className="input"
                      disabled={!isEditable}
                      value={draft.subject}
                      onChange={(e) =>
                        setEditingFollowups((prev) => ({
                          ...prev,
                          [f.id]: { ...draft, subject: e.target.value },
                        }))
                      }
                    />
                  </div>
                )}

                <div>
                  <label className="label">Message Body</label>
                  <textarea
                    className="textarea"
                    rows={3}
                    disabled={!isEditable}
                    value={draft.body}
                    onChange={(e) =>
                      setEditingFollowups((prev) => ({
                        ...prev,
                        [f.id]: { ...draft, body: e.target.value },
                      }))
                    }
                  />
                </div>

                <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
                  {isEditable && (
                    <>
                      <button
                        className="btn btn-danger"
                        disabled={busyId === f.id}
                        onClick={() => handleFollowupAction(f.id, 'reject')}
                      >
                        <X size={14} /> Reject
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={busyId === f.id}
                        onClick={() => handleFollowupAction(f.id, 'approve')}
                      >
                        <Check size={14} /> Approve & Send
                      </button>
                    </>
                  )}
                  {f.status === 'failed' && (
                    <button
                      className="btn"
                      disabled={busyId === f.id}
                      onClick={() => handleFollowupAction(f.id, 'retry')}
                    >
                      <RefreshCw size={14} /> Retry Send
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
