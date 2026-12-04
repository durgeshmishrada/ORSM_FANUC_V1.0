import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import axios from 'axios';
import { KeyRound, UserPlus } from 'lucide-react';
import AppShell from '../../app/AppShell';
import api from '../../lib/axios';
import { useSession } from '../../app/session';

interface User { id: number; username: string; role: string; is_active: boolean; created_at: string; last_login_at: string | null }
const ROLE_TEXT: Record<string, string> = {
  admin: 'Everything + users', engineer: 'Connect robot · MES · assistant', operator: 'Live · MES · assistant', viewer: 'Live · MES (read)',
};

function errorText(err: unknown): string {
  const detail = axios.isAxiosError<{ detail?: unknown }>(err) ? err.response?.data?.detail : undefined;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return 'Check the fields: username letters/digits, password at least 8 characters.';
  return 'The server did not answer.';
}

/** Own password for everyone; user administration for admins. */
export default function AccountPage() {
  const { can } = useSession();
  return (
    <AppShell title="Users & account">
      <div className="tw-account">
        <OwnPassword />
        {can('users.manage') && <UserAdmin />}
      </div>
    </AppShell>
  );
}

function OwnPassword() {
  const { user } = useSession();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (next !== repeat) { setMsg({ ok: false, text: 'The new passwords differ.' }); return; }
    try {
      await api.post('/auth/password', { current_password: current, new_password: next });
      setMsg({ ok: true, text: 'Password changed.' });
      setCurrent(''); setNext(''); setRepeat('');
    } catch (err) { setMsg({ ok: false, text: errorText(err) }); }
  };
  return (
    <section className="o-panel">
      <div className="o-kpi-label"><KeyRound size={14} aria-hidden="true" /> My password · {user?.username} ({user?.role})</div>
      <form className="tw-form-row" onSubmit={submit}>
        <input className="o-input" type="password" placeholder="Current password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required />
        <input className="o-input" type="password" placeholder="New password (min. 8)" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={8} required />
        <input className="o-input" type="password" placeholder="Repeat new password" value={repeat} onChange={(e) => setRepeat(e.target.value)} autoComplete="new-password" minLength={8} required />
        <button className="o-btn o-btn-primary o-btn-small" type="submit">Change password</button>
      </form>
      {msg && <div role="status" className={msg.ok ? 'tw-okmsg' : 'login-error'}>{msg.text}</div>}
    </section>
  );
}

function UserAdmin() {
  const client = useQueryClient();
  const { user: me } = useSession();
  const users = useQuery({ queryKey: ['users'], queryFn: async () => (await api.get<{ roles: string[]; users: User[] }>('/users')).data });
  const [form, setForm] = useState({ username: '', password: '', role: 'operator' });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const create = useMutation({
    mutationFn: async () => (await api.post<User>('/users', form)).data,
    onSuccess: (u) => { setMsg({ ok: true, text: `User ${u.username} created.` }); setForm({ username: '', password: '', role: 'operator' }); void client.invalidateQueries({ queryKey: ['users'] }); },
    onError: (err) => setMsg({ ok: false, text: errorText(err) }),
  });
  const change = useMutation({
    mutationFn: async ({ id, body }: { id: number; body: Partial<{ role: string; is_active: boolean; password: string }> }) => (await api.patch<User>(`/users/${id}`, body)).data,
    onSuccess: (u) => { setMsg({ ok: true, text: `User ${u.username} updated.` }); void client.invalidateQueries({ queryKey: ['users'] }); },
    onError: (err) => setMsg({ ok: false, text: errorText(err) }),
  });
  const resetPassword = (u: User) => {
    const password = window.prompt(`New password for ${u.username} (min. 8 characters):`);
    if (password) change.mutate({ id: u.id, body: { password } });
  };
  const roles = users.data?.roles ?? ['admin', 'engineer', 'operator', 'viewer'];

  return (
    <section className="o-panel">
      <div className="o-kpi-label"><UserPlus size={14} aria-hidden="true" /> Users (admin)</div>
      <form className="tw-form-row" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <input className="o-input" placeholder="Username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} pattern="[A-Za-z0-9_.@\-]+" required />
        <input className="o-input" type="password" placeholder="Password (min. 8)" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} minLength={8} autoComplete="new-password" required />
        <select className="o-select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {roles.map((r) => <option key={r} value={r}>{r} · {ROLE_TEXT[r]}</option>)}
        </select>
        <button className="o-btn o-btn-primary o-btn-small" type="submit" disabled={create.isPending}>Create user</button>
      </form>
      {msg && <div role="status" className={msg.ok ? 'tw-okmsg' : 'login-error'}>{msg.text}</div>}
      <div className="o-table-wrap">
        <table className="o-table tw-table">
          <thead><tr><th>User</th><th>Role</th><th>Active</th><th>Last sign-in</th><th /></tr></thead>
          <tbody>
            {(users.data?.users ?? []).map((u) => (
              <tr key={u.id}>
                <td><b>{u.username}</b>{u.id === me?.id && <span className="tw-muted"> (you)</span>}</td>
                <td>
                  <select className="o-select" value={u.role} onChange={(e) => change.mutate({ id: u.id, body: { role: e.target.value } })}>
                    {roles.map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                </td>
                <td>
                  <label className="tw-check"><input type="checkbox" checked={u.is_active} onChange={(e) => change.mutate({ id: u.id, body: { is_active: e.target.checked } })} />
                    {u.is_active ? 'on' : 'off'}</label>
                </td>
                <td>{u.last_login_at ? new Date(u.last_login_at).toLocaleString([], { hour12: false }) : 'never'}</td>
                <td><button type="button" className="o-btn o-btn-small" onClick={() => resetPassword(u)}>Reset password</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
