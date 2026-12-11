import { FormEvent, useEffect, useState } from 'react';
import { Plus, Save, Trash2 } from 'lucide-react';
import { apiRequest } from '../lib/api';
import { AppSettings, AppUser, MessageTemplate } from '../lib/types';

interface SettingsPageProps {
  user: AppUser;
  settings: AppSettings;
  onSettingsUpdated: (next: AppSettings) => void;
}

const OUTCOMES = [
  'interested',
  'not_interested',
  'connected',
  'not_connected',
  'callback_scheduled',
  'technical_glitch',
  'other',
];

export function SettingsPage({ user, settings, onSettingsUpdated }: SettingsPageProps) {
  const isAdmin = user.role === 'admin';
  const [form, setForm] = useState<AppSettings>(settings);
  const [templates, setTemplates] = useState<MessageTemplate[]>([]);
  const [dncList, setDncList] = useState<Array<{ phone: string; reason?: string }>>([]);
  const [newDncPhone, setNewDncPhone] = useState('');
  const [newTpl, setNewTpl] = useState({
    outcome: 'interested',
    channel: 'email' as 'email' | 'whatsapp',
    subject: 'Following up from Zodiac HR Consultants',
    body: 'Hi {{name}}, thank you for speaking with us regarding {{company}}.',
  });
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    setForm(settings);
  }, [settings]);

  async function loadExtras() {
    const [tplRes, dncRes] = await Promise.all([
      apiRequest<{ templates: MessageTemplate[] }>('/api/templates'),
      apiRequest<{ do_not_call: Array<{ phone: string; reason?: string }> }>('/api/dnc'),
    ]);
    setTemplates(tplRes.templates);
    setDncList(dncRes.do_not_call);
  }

  useEffect(() => {
    loadExtras().catch(() => {});
  }, []);

  async function handleSaveSettings(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setMessage(null);
    try {
      const res = await apiRequest<{ settings: AppSettings }>('/api/settings', {
        method: 'PUT',
        body: JSON.stringify(form),
      });
      onSettingsUpdated(res.settings);
      setMessage('Settings saved.');
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Failed saving settings');
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateTemplate(e: FormEvent) {
    e.preventDefault();
    await apiRequest('/api/templates', {
      method: 'POST',
      body: JSON.stringify({ ...newTpl, active: true }),
    });
    await loadExtras();
  }

  async function handleDeleteTemplate(id: string) {
    await apiRequest(`/api/templates/${id}`, { method: 'DELETE' });
    await loadExtras();
  }

  async function handleAddDnc(e: FormEvent) {
    e.preventDefault();
    if (!newDncPhone.trim()) return;
    await apiRequest('/api/dnc', {
      method: 'POST',
      body: JSON.stringify({ phone: newDncPhone.trim(), reason: 'Added from Settings' }),
    });
    setNewDncPhone('');
    await loadExtras();
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 28 }}>
      <header>
        <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
          Settings & Templates
        </h1>
        <p className="muted" style={{ margin: '6px 0 0', fontSize: 14 }}>
          Configure AI agent identity, call limits, LangGraph follow-up mode, and message templates.
        </p>
      </header>

      {!isAdmin && (
        <div className="card" style={{ borderColor: 'rgba(212,168,83,0.35)', color: 'var(--accent)' }}>
          Read-only view: only an Admin can modify organization settings, templates, or the Do Not Call registry.
        </div>
      )}

      <form onSubmit={handleSaveSettings} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}>
          <div>
            <label className="label">Company Name</label>
            <input
              className="input"
              value={form.company_name}
              onChange={(e) => setForm({ ...form, company_name: e.target.value })}
            />
          </div>
          <div>
            <label className="label">AI Agent Name</label>
            <input
              className="input"
              value={form.agent_name}
              onChange={(e) => setForm({ ...form, agent_name: e.target.value })}
            />
          </div>
          <div>
            <label className="label">Sarvam Agent Version</label>
            <input
              type="number"
              min={1}
              max={999}
              className="input mono"
              value={form.sarvam_app_version ?? 4}
              onChange={(e) => setForm({ ...form, sarvam_app_version: Number(e.target.value) })}
            />
          </div>
          <div>
            <label className="label">Max Concurrent Calls (1–4)</label>
            <input
              type="number"
              min={1}
              max={4}
              className="input mono"
              value={form.max_concurrent_calls}
              onChange={(e) => setForm({ ...form, max_concurrent_calls: Number(e.target.value) })}
            />
          </div>
          <div>
            <label className="label">Daily Call Cap</label>
            <input
              type="number"
              min={1}
              max={500}
              className="input mono"
              value={form.daily_call_cap}
              onChange={(e) => setForm({ ...form, daily_call_cap: Number(e.target.value) })}
            />
          </div>
          <div>
            <label className="label">Follow-up Mode</label>
            <select
              className="select"
              value={form.followup_mode}
              onChange={(e) =>
                setForm({ ...form, followup_mode: e.target.value as 'auto' | 'approval' })
              }
            >
              <option value="approval">Approval (Hold drafts for admin review)</option>
              <option value="auto">Auto (Send email & WhatsApp immediately)</option>
            </select>
          </div>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div className="muted" style={{ fontSize: 13, color: 'var(--accent)' }}>
            {message || ''}
          </div>
          <button className="btn btn-primary" type="submit" disabled={saving || !isAdmin}>
            <Save size={15} /> {saving ? 'Saving...' : 'Save Settings'}
          </button>
        </div>
      </form>

      <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <h2 className="display-heading" style={{ fontSize: 24, margin: 0 }}>
          Follow-up Message Templates
        </h2>

        <form onSubmit={handleCreateTemplate} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
          <div>
            <label className="label">Outcome</label>
            <select
              className="select"
              value={newTpl.outcome}
              onChange={(e) => setNewTpl({ ...newTpl, outcome: e.target.value })}
            >
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>{o}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="label">Channel</label>
            <select
              className="select"
              value={newTpl.channel}
              onChange={(e) => setNewTpl({ ...newTpl, channel: e.target.value as 'email' | 'whatsapp' })}
            >
              <option value="email">Email</option>
              <option value="whatsapp">WhatsApp</option>
            </select>
          </div>
          {newTpl.channel === 'email' && (
            <div style={{ gridColumn: '1 / -1' }}>
              <label className="label">Email Subject</label>
              <input
                className="input"
                value={newTpl.subject}
                onChange={(e) => setNewTpl({ ...newTpl, subject: e.target.value })}
              />
            </div>
          )}
          <div style={{ gridColumn: '1 / -1' }}>
            <label className="label">Body (placeholders: {'{{name}}, {{company}}, {{position}}, {{callback_time}}'})</label>
            <textarea
              className="textarea"
              rows={3}
              value={newTpl.body}
              onChange={(e) => setNewTpl({ ...newTpl, body: e.target.value })}
            />
          </div>
          <div>
            <button className="btn btn-primary" type="submit">
              <Plus size={14} /> Add Template
            </button>
          </div>
        </form>

        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Outcome</th>
                <th>Channel</th>
                <th>Subject</th>
                <th>Body</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {templates.map((t) => (
                <tr key={t.id}>
                  <td className="mono">{t.outcome}</td>
                  <td><span className="badge badge-accent">{t.channel}</span></td>
                  <td>{t.subject || '—'}</td>
                  <td style={{ maxWidth: 420 }}>{t.body}</td>
                  <td>
                    <button className="btn btn-danger" onClick={() => handleDeleteTemplate(t.id)}>
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <h2 className="display-heading" style={{ fontSize: 24, margin: 0 }}>
          Do Not Call Registry ({dncList.length})
        </h2>
        <form onSubmit={handleAddDnc} style={{ display: 'flex', gap: 10, maxWidth: 460 }}>
          <input
            className="input mono"
            placeholder="+919876543210"
            value={newDncPhone}
            onChange={(e) => setNewDncPhone(e.target.value)}
          />
          <button className="btn btn-danger" type="submit">Block Number</button>
        </form>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {dncList.map((d) => (
            <span key={d.phone} className="badge badge-danger mono">
              {d.phone}
            </span>
          ))}
        </div>
      </section>
    </div>
  );
}

