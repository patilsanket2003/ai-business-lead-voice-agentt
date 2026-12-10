import { ReactNode } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import {
  Activity,
  History,
  Home,
  LogOut,
  MessageSquare,
  Settings,
  Table2,
  Users,
} from 'lucide-react';
import { apiRequest } from '../lib/api';
import { AppUser } from '../lib/types';

interface LayoutProps {
  user: AppUser;
  companyName?: string;
  onLogout: () => void;
  children: ReactNode;
}

export function Layout({
  user,
  companyName = 'Zodiac HR Consultants',
  onLogout,
  children,
}: LayoutProps) {
  const navigate = useNavigate();

  async function handleLogout() {
    try {
      await apiRequest('/api/auth/logout', { method: 'POST' });
    } catch {
      // clear local session state regardless
    }
    onLogout();
    navigate('/login');
  }

  const navItems = [
    { to: '/', label: 'Home', icon: Home },
    { to: '/batch', label: 'Batch Sheet', icon: Table2 },
    { to: '/run', label: 'Live Run', icon: Activity },
    { to: '/history', label: 'History & Leads', icon: History },
    { to: '/whatsapp', label: 'WhatsApp', icon: MessageSquare },
    { to: '/settings', label: 'Settings', icon: Settings },
    ...(user.role === 'admin' ? [{ to: '/users', label: 'Users', icon: Users }] : []),
  ];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div>
          <div className="brand-mark">
            <div className="brand-emblem">Z</div>
            <div>
              <div style={{ fontWeight: 600, fontSize: 14, lineHeight: 1.2 }}>{companyName}</div>
              <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>
                BDE Voice Caller
              </div>
            </div>
          </div>

          <nav className="nav-list">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
                >
                  <Icon size={17} />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </nav>
        </div>

        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 16 }}>
          <div style={{ padding: '0 8px 12px' }}>
            <div style={{ fontSize: 13, fontWeight: 500 }}>{user.full_name || user.email}</div>
            <div style={{ fontSize: 11, color: 'var(--accent)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              {user.role}
            </div>
          </div>
          <button className="btn" style={{ width: '100%' }} onClick={handleLogout}>
            <LogOut size={15} />
            Sign out
          </button>
        </div>
      </aside>

      <main className="main-content fade-in">{children}</main>
    </div>
  );
}
