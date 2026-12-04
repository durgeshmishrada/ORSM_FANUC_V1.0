import { Link, NavLink, useNavigate } from 'react-router-dom';
import { Activity, BarChart3, Info, LogOut, MessageSquare, ShieldAlert, UserRound, Users } from 'lucide-react';
import { Logo, ThemeToggle } from './theme';
import { useSession } from './session';
import { isFresh, SOURCE_LABEL, useLive } from './live';
import AlarmDock from './AlarmDock';

interface NavItem { to: string; label: string; icon: React.ReactNode; permission: string }
const NAV: NavItem[] = [
  { to: '/live', label: 'Live', icon: <Activity size={20} aria-hidden="true" />, permission: 'live.read' },
  { to: '/mes', label: 'MES', icon: <BarChart3 size={20} aria-hidden="true" />, permission: 'mes.read' },
  { to: '/alarms', label: 'Alarms', icon: <ShieldAlert size={20} aria-hidden="true" />, permission: 'audit.read' },
  { to: '/assistant', label: 'Assistant', icon: <MessageSquare size={20} aria-hidden="true" />, permission: 'ai.ask' },
  { to: '/about', label: 'About', icon: <Info size={20} aria-hidden="true" />, permission: '' },
  { to: '/account', label: 'Users', icon: <Users size={20} aria-hidden="true" />, permission: '' },
];

const STATE_TEXT: Record<string, string> = {
  disconnected: 'Not connected', connecting: 'Connecting…', receiving: 'Receiving data', no_data: 'Connected · no data', failed: 'Connection failed',
};

/** Frame of every page (same layout as the OMINISIGHT MES): menu on the left, title on top, robot status strip below. */
export default function AppShell({ title, actions, children }: { title: string; actions?: React.ReactNode; children: React.ReactNode }) {
  const { user, signOut, can } = useSession();
  const navigate = useNavigate();
  const role = user ? user.role.charAt(0).toUpperCase() + user.role.slice(1) : '';
  const items = NAV.filter((n) => !n.permission || can(n.permission));
  const switchUser = () => { signOut(); navigate('/?signin=1', { replace: true }); };
  return (
    <div className="o-app o-frame">
      <nav className="o-rail" aria-label="Sections">
        {items.map((n) => (
          <NavLink key={n.to} to={n.to} className={({ isActive }) => `o-rail-item${isActive ? ' o-rail-active' : ''}`} title={n.label}>
            {n.icon}<span>{n.label}</span>
          </NavLink>
        ))}
      </nav>
      <div className="o-frame-main">
        <div className="o-frame-head">
          <header className="o-topbar">
            <div className="o-topbar-left">
              <Logo height={22} />
              <h1 className="o-page-title">{title}</h1>
            </div>
            <div className="o-topbar-right">
              {actions}
              <ThemeToggle />
              {user && (
                <>
                  <Link to="/account" className="o-user o-user-link" aria-label={`Account of ${user.username}, ${role}`}>
                    <UserRound size={18} aria-hidden="true" /><span className="o-user-text"><strong>{user.username}</strong> · {role}</span>
                  </Link>
                  <button type="button" className="o-icon-btn" onClick={switchUser} aria-label="Sign out / switch user" title="Sign out / switch user">
                    <LogOut size={18} aria-hidden="true" />
                  </button>
                </>
              )}
            </div>
          </header>
          <StatusStrip />
        </div>
        <main className="o-page">{children}</main>
        {can('live.read') && <AlarmDock />}
      </div>
    </div>
  );
}

function StatusStrip() {
  const { connection: c, health, latest, socket } = useLive();
  const state = c?.state ?? 'disconnected';
  const fresh = isFresh(latest);
  const tone = state === 'receiving' && fresh ? 'ok' : state === 'failed' || state === 'no_data' ? 'bad' : state === 'connecting' ? 'warn' : 'idle';
  const db = health.db;
  return (
    <section className="o-strip" aria-label="Robot status">
      <Cell label="Robot" value={c?.model_name ?? 'FANUC M-20iD/25'} detail={c?.ip ?? 'no controller selected'} tone="none" />
      <Cell label="Connection" value={STATE_TEXT[state] ?? state} detail={c?.source ? SOURCE_LABEL[c.source] ?? c.source : undefined} tone={tone} />
      <Cell label="Data" value={fresh ? `${Math.round(health.rate_hz ?? 0)} Hz` : latest ? 'stale' : '—'}
        detail={latest ? new Date(latest.t * 1000).toLocaleTimeString([], { hour12: false }) : undefined} tone={fresh ? 'ok' : latest ? 'warn' : 'none'} />
      <Cell label="Database" value={db ? (db.connected ? 'Recording' : 'Offline') : '—'}
        detail={db ? (db.connected ? `${db.written_samples.toLocaleString()} rows` : `buffered ${db.backlog}`) : undefined}
        tone={db ? (db.connected ? 'ok' : 'bad') : 'none'} />
      <Cell label="Server link" value={socket === 'open' ? 'Online' : 'Reconnecting'} tone={socket === 'open' ? 'ok' : 'warn'} />
    </section>
  );
}

function Cell({ label, value, detail, tone }: { label: string; value: string; detail?: string; tone: 'ok' | 'bad' | 'warn' | 'idle' | 'none' }) {
  return (
    <div className={`o-strip-cell${tone !== 'none' ? ` o-strip-${tone}` : ''}`}>
      <span className="o-strip-label">{label}</span>
      <span className="o-strip-value">{tone !== 'none' && <span className="o-dot" aria-hidden="true" />}{value}</span>
      {detail && <span className="o-strip-detail">{detail}</span>}
    </div>
  );
}
