import { useCallback, useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Layout } from './components/Layout';
import { apiRequest } from './lib/api';
import { supabase } from './lib/supabase';
import { AppSettings, AppUser } from './lib/types';
import { BatchSheetPage } from './pages/BatchSheetPage';
import { CallDetailPage } from './pages/CallDetailPage';
import { ConnectWhatsAppPage } from './pages/ConnectWhatsAppPage';
import { HistoryPage } from './pages/HistoryPage';
import { HomePage } from './pages/HomePage';
import { LiveRunPage } from './pages/LiveRunPage';
import { LoginPage } from './pages/LoginPage';
import { SettingsPage } from './pages/SettingsPage';
import { UsersPage } from './pages/UsersPage';

const DEFAULT_SETTINGS: AppSettings = {
  company_name: 'Zodiac HR Consultants',
  agent_name: 'Zodiac Voice Assistant',
  max_concurrent_calls: 4,
  daily_call_cap: 100,
  followup_mode: 'approval',
  calling_hours: { start: '09:30', end: '19:30', timezone: 'Asia/Kolkata' },
};

export function App() {
  const [loading, setLoading] = useState(true);
  const [user, setUser] = useState<AppUser | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);

  const loadSessionAndProfile = useCallback(async () => {
    setLoading(true);
    setAuthError(null);
    try {
      const { data } = await supabase.auth.getSession();
      if (!data.session) {
        setUser(null);
        return;
      }
      const me = await apiRequest<AppUser>('/api/me');
      setUser(me);
      const st = await apiRequest<{ settings: AppSettings }>('/api/settings');
      setSettings(st.settings);
    } catch (err) {
      setUser(null);
      setAuthError(err instanceof Error ? err.message : 'Unable to verify account');
      await supabase.auth.signOut();
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSessionAndProfile();
    const { data: sub } = supabase.auth.onAuthStateChange((event) => {
      if (event === 'SIGNED_OUT') {
        setUser(null);
      }
    });
    return () => sub.subscription.unsubscribe();
  }, [loadSessionAndProfile]);

  if (loading) {
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', color: 'var(--text-muted)' }}>
        Loading Zodiac Console...
      </div>
    );
  }

  return (
    <BrowserRouter>
      {!user ? (
        <Routes>
          <Route
            path="/login"
            element={<LoginPage onSuccess={loadSessionAndProfile} externalError={authError} />}
          />
          <Route path="*" element={<Navigate to="/login" replace />} />
        </Routes>
      ) : (
        <Layout user={user} companyName={settings.company_name}>
          <Routes>
            <Route path="/" element={<HomePage settings={settings} />} />
            <Route path="/batch" element={<BatchSheetPage />} />
            <Route path="/run" element={<LiveRunPage />} />
            <Route path="/run/:batchId" element={<LiveRunPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/calls/:callId" element={<CallDetailPage />} />
            <Route path="/whatsapp" element={<ConnectWhatsAppPage />} />
            <Route
              path="/settings"
              element={<SettingsPage settings={settings} onSettingsUpdated={setSettings} />}
            />
            {user.role === 'admin' && <Route path="/users" element={<UsersPage />} />}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      )}
    </BrowserRouter>
  );
}

export default App;

