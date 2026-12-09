import { FormEvent, useEffect, useState } from 'react';
import { UserPlus } from 'lucide-react';
import { apiRequest } from '../lib/api';
import { AppUser } from '../lib/types';

export function UsersPage() {
  const [users, setUsers] = useState<AppUser[]>([]);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [role, setRole] = useState<'admin' | 'employee'>('employee');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function loadUsers() {
    const res = await apiRequest<{ users: AppUser[] }>('/api/users');
    setUsers(res.users);
  }

  useEffect(() => {
    loadUsers().catch((e) => setError(e.message));
  }, []);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await apiRequest('/api/users', {
        method: 'POST',
        body: JSON.stringify({ email, password, full_name: fullName, role }),
      });
      setEmail('');
      setPassword('');
      setFullName('');
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed creating user');
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(u: AppUser) {
    setError(null);
    try {
      await apiRequest(`/api/users/${u.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ active: !u.active }),
      });
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed updating user');
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
      <header>
        <h1 className="display-heading" style={{ fontSize: 34, margin: 0 }}>
          User Management
        </h1>
        <p className="muted" style={{ margin: '6px 0 0', fontSize: 14 }}>
          Admin-only provisioning. Self sign-up is disabled across the application.
        </p>
      </header>

      {error && (
        <div className="card" style={{ color: 'var(--danger)', padding: 14 }}>
          {error}
        </div>
      )}

      <form onSubmit={handleCreate} className="card" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 14, alignItems: 'end' }}>
        <div>
          <label className="label">Full Name</label>
          <input className="input" required value={fullName} onChange={(e) => setFullName(e.target.value)} />
        </div>
        <div>
          <label className="label">Email</label>
          <input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="label">Initial Password</label>
          <input className="input" type="password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <div>
          <label className="label">Role</label>
          <select className="select" value={role} onChange={(e) => setRole(e.target.value as 'admin' | 'employee')}>
            <option value="employee">employee</option>
            <option value="admin">admin</option>
          </select>
        </div>
        <button className="btn btn-primary" type="submit" disabled={busy}>
          <UserPlus size={15} /> Create Login
        </button>
      </form>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td style={{ fontWeight: 500 }}>{u.full_name}</td>
                <td>{u.email || '—'}</td>
                <td><span className="badge badge-accent">{u.role}</span></td>
                <td>
                  <span className={`badge ${u.active ? 'badge-ok' : 'badge-danger'}`}>
                    {u.active ? 'Active' : 'Deactivated'}
                  </span>
                </td>
                <td style={{ textAlign: 'right' }}>
                  <button className="btn" onClick={() => toggleActive(u)}>
                    {u.active ? 'Deactivate' : 'Activate'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

