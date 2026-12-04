import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertOctagon, ChevronDown, ChevronUp, ShieldAlert } from 'lucide-react';
import api from '../lib/axios';
import { useLive } from './live';

export interface ActiveAlarm {
  code: string; message: string; t: string; source: string; in_manual: boolean; title: string;
  cause: string | null; solution: string[]; safety: string | null; page: number | null; simplified: boolean;
}

const OPEN_EVENT = 'alarm-dock:open';

/** Open the alarm card (from the Live banner), optionally at one code. */
export function openAlarmDock(code?: string) {
  window.dispatchEvent(new CustomEvent(OPEN_EVENT, { detail: code }));
}

/** Active alarms of the current robot session: one shared query, refreshed at once by alarm events on the live stream. */
export function useActiveAlarms() {
  const client = useQueryClient();
  const { events } = useLive();
  const q = useQuery({
    queryKey: ['alarms-active'], refetchInterval: 5000,
    queryFn: async () => (await api.get<{ robot_id: string | null; alarms: ActiveAlarm[] }>('/alarms/active')).data,
  });
  const lastAlarmEvent = events.find((e) => e.type === 'alarm' || e.type === 'alarm_clear');
  const marker = lastAlarmEvent ? `${lastAlarmEvent.t}-${lastAlarmEvent.type}-${lastAlarmEvent.code}` : '';
  useEffect(() => { if (marker) void client.invalidateQueries({ queryKey: ['alarms-active'] }); }, [marker, client]);
  return useMemo(() => q.data?.alarms ?? [], [q.data]);
}

/** Active robot alarms on every page: error, cause, and the solution just below. It can be minimised but not closed;
 *  it goes away only when the robot reports the alarm cleared. A new alarm opens it again. */
export default function AlarmDock() {
  const alarms = useActiveAlarms();
  const key = alarms.map((a) => `${a.code}@${a.t}`).join('|');
  const [minimisedFor, setMinimisedFor] = useState<string>(() => sessionStorage.getItem('alarm-dock-min') ?? '');
  const minimised = minimisedFor === key;            // minimising holds only for the alarms shown at that moment
  const setMin = (v: boolean) => { const k = v ? key : ''; setMinimisedFor(k); sessionStorage.setItem('alarm-dock-min', k); };
  const [index, setIndex] = useState(0);
  useEffect(() => { setIndex(0); }, [key]);
  useEffect(() => {
    const open = (e: Event) => {
      const code = (e as CustomEvent<string | undefined>).detail;
      setMinimisedFor(''); sessionStorage.setItem('alarm-dock-min', '');
      const i = code ? alarms.findIndex((a) => a.code === code) : -1;
      if (i >= 0) setIndex(i);
    };
    window.addEventListener(OPEN_EVENT, open);
    return () => window.removeEventListener(OPEN_EVENT, open);
  }, [alarms]);

  if (!alarms.length) return null;
  const a = alarms[Math.min(index, alarms.length - 1)];
  const since = new Date(a.t).toLocaleTimeString([], { hour12: false });

  if (minimised) {
    return (
      <button type="button" className="tw-dock-pill" onClick={() => setMin(false)} aria-label={`${alarms.length} active alarm(s), show`}>
        <AlertOctagon size={16} aria-hidden="true" /> {alarms.length} active alarm{alarms.length > 1 ? 's' : ''} · <code>{alarms[0].code}</code>
        <ChevronUp size={16} aria-hidden="true" />
      </button>
    );
  }
  return (
    <aside className="tw-dock" role="alert" aria-live="assertive" aria-label="Active robot alarm">
      <header className="tw-dock-head">
        <AlertOctagon size={20} aria-hidden="true" />
        <div className="tw-dock-title">
          <code>{a.code}</code> <strong>{a.title}</strong>
          <small>active since {since}{a.source === 'simulated' ? ' · SIMULATED' : ''}</small>
        </div>
        <button type="button" className="o-icon-btn" onClick={() => setMin(true)} aria-label="Minimise" title="Minimise (stays until the alarm is cleared)">
          <ChevronDown size={18} aria-hidden="true" />
        </button>
      </header>
      {a.message && a.message !== a.title && <p className="tw-dock-msg">{a.message}</p>}
      <section>
        <div className="tw-dock-label">Cause</div>
        <p>{a.cause ?? 'This code is not in the loaded alarm manual.'}</p>
      </section>
      <section>
        <div className="tw-dock-label">Solution</div>
        {a.solution.length ? <ol>{a.solution.map((s, i) => <li key={i}>{s}</li>)}</ol> : <p className="tw-muted">No steps in the manual for this code.</p>}
      </section>
      {a.safety && <p className="tw-dock-safety"><ShieldAlert size={14} aria-hidden="true" /> {a.safety}</p>}
      <footer className="tw-dock-foot">
        <span className="tw-muted">{a.in_manual ? `${a.simplified ? 'Simple words by the local AI, checked against the' : 'From the'} maintenance manual${a.page ? `, page ${a.page}` : ''}.` : ''} Clears when the robot is reset.</span>
        {alarms.length > 1 && (
          <span className="tw-dock-nav">
            <button type="button" className="o-btn o-btn-small" disabled={index === 0} onClick={() => setIndex(index - 1)}>‹</button>
            {index + 1} / {alarms.length}
            <button type="button" className="o-btn o-btn-small" disabled={index >= alarms.length - 1} onClick={() => setIndex(index + 1)}>›</button>
          </span>
        )}
      </footer>
    </aside>
  );
}
