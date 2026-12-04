import { lazy, Suspense, useState } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { useSession } from '../app/session';
import { Logo, ThemeToggle } from '../app/theme';

const HologramStage = lazy(() => import('./hologram/HologramStage'));   // 3D loads after the form

const TAGS = ['FANUC', 'Live 3D twin', 'MES', 'Alarms & fixes', 'Audit trail', 'Forecast', 'Local AI'];

/** Where a signed-in user starts: the page that sent them here, else Live (robot connection first). */
function startPage(requested: string | null, canReadLive: boolean): string {
  if (requested && requested.startsWith('/') && !requested.startsWith('//') && requested !== '/') return requested;
  return canReadLive ? '/live' : '/account';
}

/**
 * The entry page is only the sign-in (industrial design, light and dark theme; showcase: a projector casting an augmented-reality V8 engine hologram). Sections are chosen afterwards from the menu on
 * the left of every page. `/?signin=/plan` (sent by a protected page) returns there after signing in.
 */
export default function Landing() {
  const { user, loading, signIn, can } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const requested = params.get('signin');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!loading && user) return <Navigate to={startPage(requested, can('live.read'))} replace />;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const result = await signIn(username, password);
    setBusy(false);
    if (!result.ok) setError(result.error);
    else navigate(startPage(requested, true), { replace: true });   // the page itself checks the role
  };
  const capsCheck = (e: React.KeyboardEvent) => setCaps(e.getModifierState('CapsLock'));

  return (
    <div className="login-shell">
      <section className="login-intro">
        <div className="login-brand">
          <Logo height={34} />
          <span className="login-edition">ORSM · Robotic System Monitoring</span>
        </div>

        <div className="login-message">
          <div className="login-eyebrow">ORSM · OMINISIGHT Robotic System Monitoring</div>
          <h1>Every robot move, every stop explained.</h1>
          <p>Live 3D twin, cycles and availability, alarms with cause and fix, and a local AI assistant. Read-only, on your plant network.</p>
        </div>

        <div className="login-art">
          <Suspense fallback={null}><HologramStage /></Suspense>
        </div>

        <div className="login-bottom">
          <div className="login-chip"><span className="login-chip-dot" aria-hidden="true" />Runs offline · your data stays in the plant</div>
          <ul className="login-tags" aria-label="What OMINISIGHT connects">
            {TAGS.map((t) => <li key={t}>{t}</li>)}
          </ul>
        </div>
      </section>

      <section className="login-form-side">
        <div className="login-theme"><Link to="/about" className="login-about">About OMINISIGHT</Link><ThemeToggle /></div>
        <div className="login-card">
          <div className="login-mobile-brand">
            <Logo height={30} />
          </div>
          <div className="login-eyebrow">Secure workspace</div>
          <h2>Welcome back</h2>
          <p>Sign in with your plant account to continue.</p>

          <form onSubmit={submit} className="login-form">
            <div className="login-field">
              <label htmlFor="username">Username</label>
              <input id="username" type="text" autoComplete="username" placeholder="Enter your username" autoFocus
                value={username} onChange={(e) => setUsername(e.target.value)} onKeyUp={capsCheck} required />
            </div>
            <div className="login-field">
              <label htmlFor="password">Password</label>
              <div className="login-pass">
                <input id="password" type={show ? 'text' : 'password'} autoComplete="current-password" placeholder="Enter your password"
                  value={password} onChange={(e) => setPassword(e.target.value)} onKeyUp={capsCheck} required />
                <button type="button" className="login-eye" onClick={() => setShow((v) => !v)}
                  aria-label={show ? 'Hide password' : 'Show password'} title={show ? 'Hide password' : 'Show password'}>
                  {show ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
                </button>
              </div>
              {caps && <span className="login-caps">Caps Lock is on</span>}
            </div>
            {error && <div role="alert" className="login-error">{error}</div>}
            <button type="submit" className="login-submit" disabled={busy || loading}>
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          </form>

          <div className="login-foot">
            <ShieldCheck size={14} aria-hidden="true" />
            Your session is protected and access is monitored.
          </div>
        </div>
      </section>
    </div>
  );
}
