import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import axios from 'axios';
import { AlertOctagon, PlugZap, Unplug } from 'lucide-react';
import AppShell from '../../app/AppShell';
import api from '../../lib/axios';
import { useSession } from '../../app/session';
import { useTheme } from '../../app/theme';
import { isFresh, SOURCE_LABEL, useLive, type Connection, type RobotInfo } from '../../app/live';
import { Twin } from './twin';
import { openAlarmDock, useActiveAlarms } from '../../app/AlarmDock';
import SpeedChart, { COLORS } from './SpeedChart';

const fmt = (v: number | null | undefined, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? '—' : v.toFixed(d));
const time = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour12: false });

/** ORSM Live page: first the robot connection (IP + model), then the live twin and data. */
export default function LivePage() {
  const { connection, robot } = useLive();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  const state = connection?.state ?? 'disconnected';
  const showLive = state === 'receiving' || state === 'no_data' || state === 'connecting';

  const disconnect = async () => {
    setBusy(true);
    try { await api.post('/robot/disconnect'); } finally { setBusy(false); }
  };
  const actions = showLive && can('robot.connect')
    ? <button type="button" className="o-btn o-btn-small" onClick={disconnect} disabled={busy}><Unplug size={16} aria-hidden="true" /> Disconnect</button>
    : null;

  return (
    <AppShell title="Live robot" actions={actions}>
      {!showLive || !robot ? <ConnectPanel /> : <LiveView robot={robot} />}
    </AppShell>
  );
}

function ConnectPanel() {
  const { can } = useSession();
  const { connection, setConnection } = useLive();
  const models = useQuery({ queryKey: ['models'], queryFn: async () => (await api.get<{ id: string; name: string }[]>('/robot/models')).data });
  const last = useQuery({ queryKey: ['connection'], queryFn: async () => (await api.get<Connection & { last_used: { controller: string; model: string } | null; simulator_available: boolean }>('/robot/connection')).data });
  const [ip, setIp] = useState('');
  const [model, setModel] = useState('fanuc-m20id-25');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (last.data?.last_used && !ip) {
      setIp(last.data.last_used.controller);
      setModel(last.data.last_used.model);
    }
  }, [last.data, ip]);

  const connectTo = async (address: string) => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.post<Connection>('/robot/connect', { ip: address, model });
      setConnection(res.data);
      if (res.data.state === 'failed') setError(res.data.error);
    } catch (err) {
      const detail = axios.isAxiosError<{ detail?: unknown }>(err) ? err.response?.data?.detail : undefined;
      setError(typeof detail === 'string' ? detail : Array.isArray(detail) ? 'Check the IP address and the model.' : 'The server did not answer.');
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: React.FormEvent) => { e.preventDefault(); void connectTo(ip.trim()); };

  const failed = connection?.state === 'failed';
  return (
    <div className="tw-connect">
      <section className="o-panel tw-connect-card">
        <div className="login-eyebrow">Robot connection</div>
        <h2>Connect to the robot controller</h2>
        <p className="tw-muted">The app reads the controller only: it never moves the robot or changes its settings.
          The PC must be on the same network as the controller.</p>
        {!can('robot.connect') && <div className="o-empty-bad" role="alert">Your role can view live data but not connect a robot. Ask an engineer or admin.</div>}
        <form onSubmit={submit} className="tw-connect-form">
          <label className="tw-field">
            <span>Controller IP address</span>
            <input className="o-input o-input-lg" value={ip} onChange={(e) => setIp(e.target.value)} placeholder="e.g. 192.168.1.10"
              required disabled={!can('robot.connect')} autoFocus inputMode="decimal" />
          </label>
          <label className="tw-field">
            <span>Robot model</span>
            <select className="o-select o-input-lg" value={model} onChange={(e) => setModel(e.target.value)} disabled={!can('robot.connect')}>
              {(models.data ?? [{ id: 'fanuc-m20id-25', name: 'FANUC M-20iD/25' }]).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </label>
          <button type="submit" className="o-btn o-btn-primary tw-connect-btn" disabled={busy || !can('robot.connect')}>
            <PlugZap size={18} aria-hidden="true" /> {busy ? 'Checking the controller…' : 'Connect'}
          </button>
        </form>
        {last.data?.simulator_available && can('robot.connect') && (
          <div className="tw-sim">
            <span className="tw-muted">No robot here? The simulator runs the same screens with simulated data, labelled SIMULATED.</span>
            <button type="button" className="o-btn o-btn-small" onClick={() => void connectTo('simulator')} disabled={busy}>Use simulator</button>
          </div>
        )}
        {(error || failed) && <div role="alert" className="login-error">{error ?? connection?.error}</div>}
        {connection?.channels && Object.keys(connection.channels).length > 0 && (
          <div className="tw-channels">
            <span className="tw-muted">Interfaces found on {connection.ip}:</span>
            {Object.entries(connection.channels).map(([name, ok]) => (
              <span key={name} className={`o-badge ${ok ? 'tw-ok' : 'tw-off'}`}>{name.toUpperCase()} {ok ? 'open' : 'closed'}</span>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function LiveView({ robot }: { robot: RobotInfo }) {
  const { connection, latest, sampleRef, events, health } = useLive();
  const { theme } = useTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const twinRef = useRef<Twin | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const fresh = isFresh(latest);

  useEffect(() => {
    if (!canvasRef.current) return;
    const twin = new Twin(canvasRef.current, robot, theme === 'light' ? 'light' : 'dark');
    twinRef.current = twin;
    twin.load().then(() => setLoaded(true)).catch((e: Error) => setLoadError(e.message));
    let raf = 0;
    const loop = () => {
      const s = sampleRef.current;
      twin.setTarget(s && isFresh(s) ? s.q : null);
      raf = requestAnimationFrame(loop);
    };
    loop();
    return () => { cancelAnimationFrame(raf); twin.dispose(); twinRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [robot]);
  useEffect(() => { twinRef.current?.setTheme(theme === 'light' ? 'light' : 'dark'); }, [theme]);

  const s = latest;
  const alarms = useActiveAlarms();
  return (
    <div className="tw-live">
      <section className="tw-view o-panel">
        <canvas ref={canvasRef} className="tw-canvas" />
        {!loaded && <div className="tw-overlay">{loadError ? `3D model failed to load: ${loadError}` : 'Loading FANUC model…'}</div>}
        {connection && connection.state !== 'receiving' && (
          <div className="tw-banner tw-banner-warn" role="status">
            {connection.state === 'connecting' ? `Connecting to ${connection.ip}…` : `Connected to ${connection.ip}, but no position data yet.`}
            {connection.read_error && <small> {connection.read_error}</small>}
          </div>
        )}
        {connection?.state === 'receiving' && !fresh && s && <div className="tw-banner tw-banner-warn">No new data since {time(s.t)} · values below are not live</div>}
        {alarms.length > 0 && (
          <div className="tw-banner tw-banner-bad tw-alarm-banner" role="alert">
            {alarms.map((a) => (
              <div key={a.code} className="tw-alarm-row">
                <AlertOctagon size={18} aria-hidden="true" />
                <div className="tw-alarm-text">
                  <div><b>{a.code}</b> {a.title} <small>since {new Date(a.t).toLocaleTimeString([], { hour12: false })}{a.source === 'simulated' ? ' · simulated' : ''}</small></div>
                  {a.solution[0] && <div className="tw-alarm-step">First step: {a.solution[0]}</div>}
                </div>
                <button type="button" className="o-btn o-btn-small" onClick={() => openAlarmDock(a.code)}>Cause &amp; solution</button>
              </div>
            ))}
          </div>
        )}
        <span className={`tw-source tw-source-${connection?.source ?? 'none'}`}>{SOURCE_LABEL[connection?.source ?? ''] ?? '—'}</span>
        <div className="tw-tcp">
          <div className="o-kpi-label">TCP · world (mm, deg)</div>
          <div className="tw-tcp-grid">
            {['X', 'Y', 'Z', 'W', 'P', 'R'].map((k, i) => <span key={k}><em>{k}</em>{fresh && s?.tcp ? fmt(s.tcp[i], i < 3 ? 1 : 2) : '—'}</span>)}
          </div>
          <div className="tw-tcp-speed">{fresh ? fmt(s?.tcp_speed, 0) : '—'} <small>mm/s</small></div>
        </div>
      </section>

      <aside className={`tw-side${fresh ? '' : ' tw-stale'}`}>
        <section className="o-panel tw-state">
          <KV k="Mode" v={s?.mode} /><KV k="Status" v={s?.status} /><KV k="Program" v={s?.program} />
          <KV k="Line" v={s?.line} /><KV k="Override" v={s?.override !== null && s?.override !== undefined ? `${s.override} %` : null} />
          <KV k="Rate" v={fresh ? `${fmt(health.rate_hz, 1)} Hz` : null} />
        </section>
        <section className="o-panel">
          <div className="o-kpi-label">Joints <small className="tw-muted">angle · deg/s · speed use · limit margin</small></div>
          <table className="tw-joints">
            <tbody>
              {robot.axes.map((axis, i) => {
                const q = s?.q[i];
                const qd = s?.qd?.[i] ?? 0;
                const [lo, hi] = robot.limits[i];
                const use = Math.min(1, Math.abs(qd) / robot.max_speed[i]);
                const margin = q === undefined ? 0 : Math.max(0, Math.min(q - lo, hi - q)) / ((hi - lo) / 2);
                return (
                  <tr key={axis}>
                    <th style={{ color: COLORS[i] }}>{axis}</th>
                    <td className="num">{fresh ? `${fmt(q, 2)}°` : '—'}</td>
                    <td className="num">{fresh ? fmt(qd, 1) : '—'}</td>
                    <td className="bar" title={`${Math.round(use * 100)} % of ${robot.max_speed[i]} deg/s`}><i style={{ width: `${fresh ? use * 100 : 0}%` }} /></td>
                    <td className="bar" title={q === undefined ? '' : `${fmt(Math.min(q - lo, hi - q), 1)}° to the nearest limit (${lo}…${hi})`}>
                      <i className={margin < 0.1 ? 'low' : 'margin'} style={{ width: `${fresh ? margin * 100 : 0}%` }} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
        <section className="o-panel">
          <div className="o-kpi-label">Signals</div>
          {connection?.source === 'live'
            ? <p className="tw-muted">I/O signals are read once the fast channel (SNPX) or the cell's signal map is set up.</p>
            : <div className="tw-io">{Object.entries(robot.signals).map(([bit, name]) => (
              <span key={bit} className={`tw-lamp${s && (Math.floor(s.dio / 2 ** Number(bit)) & 1) ? ' on' : ''}`}><i />{name}</span>))}</div>}
        </section>
        <section className="o-panel tw-events">
          <div className="o-kpi-label">Events</div>
          <ol>
            {events.slice(0, 60).map((e, k) => (
              <li key={`${e.t}-${k}`} className={`tw-ev-${e.type}`}><time>{time(e.t)}</time><b>{e.type.replace('_', ' ')}</b> {e.code && <code>{e.code}</code>} {e.message}</li>
            ))}
            {events.length === 0 && <li className="tw-muted">No events yet.</li>}
          </ol>
        </section>
      </aside>

      <section className="o-panel tw-chart">
        <div className="o-kpi-label">Joint speed · last 30 s <small className="tw-muted">deg/s</small></div>
        <SpeedChart axes={robot.axes} />
      </section>
    </div>
  );
}

function KV({ k, v }: { k: string; v: string | number | null | undefined }) {
  return <div className="tw-kv"><span>{k}</span><b>{v ?? '—'}</b></div>;
}

