import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import AppShell from '../../app/AppShell';
import api from '../../lib/axios';
import ForecastPanel from './ForecastPanel';

interface Summary {
  robot_id: string | null; empty?: boolean; hours: number; sources: string[]; data_seconds: number; coverage_pct: number;
  moving_seconds: number; moving_pct: number | null; path_m: number; availability_pct: number | null;
  status_time: { status: string; seconds: number }[];
  cycles: { count: number; median_s: number | null; best_s: number | null; mean_s: number | null; last: { t: string; duration_s: number }[]; note: string | null };
  alarms: { t: string; code: string; message: string; cleared: string | null; duration_s: number | null; source: string }[];
  alarm_count: number; stop_seconds: number; hourly: { hour: string; data_s: number; moving_s: number }[];
  peak_joint_speed: (number | null)[]; last_t: string | null;
}

const RANGES = [1, 8, 24, 168];
const dur = (s: number | null | undefined) => {
  if (s === null || s === undefined) return '—';
  if (s < 60) return `${s.toFixed(0)} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;
};
const clock = (iso: string) => new Date(iso).toLocaleString([], { hour12: false, month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });

/** MES view of the robot: computed only from what was recorded; missing signals are named, never estimated. */
export default function MesPage() {
  const [hours, setHours] = useState(8);
  const q = useQuery({
    queryKey: ['mes', hours],
    queryFn: async () => (await api.get<Summary>('/mes/summary', { params: { hours } })).data,
    refetchInterval: 10000,
  });
  const actions = (
    <select className="o-select" value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Time range">
      {RANGES.map((h) => <option key={h} value={h}>{h < 24 ? `Last ${h} h` : h === 24 ? 'Last 24 h' : 'Last 7 days'}</option>)}
    </select>
  );
  const d = q.data;
  return (
    <AppShell title="MES · Robot performance" actions={actions}>
      {q.isLoading && <div className="o-empty">Loading…</div>}
      {q.isError && <div className="o-empty o-empty-bad">Could not load the MES data (database not reachable?).</div>}
      {d && (d.empty || !d.data_seconds) && <div className="o-empty">No recorded robot data in this period yet. Connect the robot on the Live page; recording starts automatically.</div>}
      {d && !d.empty && d.data_seconds > 0 && (
        <div className="tw-mes">
          <div className="tw-mes-meta tw-muted">{d.robot_id} · sources: {d.sources.join(', ') || '—'} · last data {d.last_t ? clock(d.last_t) : '—'}</div>
          <div className="tw-kpis">
            <Kpi label="Availability" value={d.availability_pct !== null ? `${d.availability_pct} %` : '—'}
              note={d.availability_pct === null ? 'Robot status not reported yet' : 'running ÷ time with status'} />
            <Kpi label="Robot moving" value={d.moving_pct !== null ? `${d.moving_pct} %` : '—'} note={`${dur(d.moving_seconds)} of ${dur(d.data_seconds)} recorded`} />
            <Kpi label="Cycles" value={String(d.cycles.count)} note={d.cycles.note ?? `median ${d.cycles.median_s ?? '—'} s · best ${d.cycles.best_s ?? '—'} s`} />
            <Kpi label="Alarms" value={String(d.alarm_count)} note={`stopped ${dur(d.stop_seconds)}`} />
            <Kpi label="Data coverage" value={`${d.coverage_pct} %`} note={`of the last ${d.hours} h`} />
            <Kpi label="TCP path" value={`${d.path_m} m`} note="distance travelled" />
          </div>
          <div className="tw-mes-grid">
            <section className="o-panel">
              <div className="o-kpi-label">Cycle time · last {d.cycles.last.length} cycles</div>
              {d.cycles.last.length ? <Bars values={d.cycles.last.map((c) => c.duration_s)} unit="s" ref_={d.cycles.median_s} /> : <p className="tw-muted">{d.cycles.note}</p>}
            </section>
            <section className="o-panel">
              <div className="o-kpi-label">Moving time per hour (min)</div>
              <Bars values={d.hourly.map((h) => h.moving_s / 60)} unit="min" labels={d.hourly.map((h) => new Date(h.hour).getHours().toString().padStart(2, '0'))} />
            </section>
            <section className="o-panel">
              <div className="o-kpi-label">Time by robot status</div>
              <table className="o-table tw-table"><tbody>
                {d.status_time.map((s) => <tr key={s.status}><td>{s.status}</td><td className="num">{dur(s.seconds)}</td>
                  <td className="num">{((100 * s.seconds) / d.data_seconds).toFixed(1)} %</td></tr>)}
              </tbody></table>
            </section>
            <section className="o-panel">
              <div className="o-kpi-label">Peak joint speed (deg/s)</div>
              <table className="o-table tw-table"><tbody>
                {d.peak_joint_speed.map((v, i) => <tr key={i}><td>J{i + 1}</td><td className="num">{v ?? '—'}</td></tr>)}
              </tbody></table>
            </section>
            <div className="tw-mes-wide"><ForecastPanel /></div>
          </div>
          <section className="o-panel">
            <div className="o-kpi-label">Alarms and stops</div>
            {d.alarms.length === 0 ? <p className="tw-muted">No alarms in this period.</p> : (
              <div className="o-table-wrap"><table className="o-table tw-table">
                <thead><tr><th>Raised</th><th>Code</th><th>Message</th><th>Cleared</th><th className="num">Stop</th><th>Source</th></tr></thead>
                <tbody>{[...d.alarms].reverse().map((a, k) => (
                  <tr key={k}><td>{clock(a.t)}</td><td><code>{a.code}</code></td><td>{a.message}</td>
                    <td>{a.cleared ? clock(a.cleared) : <span className="tw-bad">active</span>}</td><td className="num">{dur(a.duration_s)}</td><td>{a.source}</td></tr>
                ))}</tbody>
              </table></div>
            )}
          </section>
        </div>
      )}
    </AppShell>
  );
}

function Kpi({ label, value, note }: { label: string; value: string; note: string }) {
  return <div className="o-kpi"><span className="o-kpi-label">{label}</span><span className="o-kpi-big">{value}</span><span className="o-kpi-note">{note}</span></div>;
}

function Bars({ values: raw, unit, labels, ref_ }: { values: (number | null)[]; unit: string; labels?: string[]; ref_?: number | null }) {
  const values = raw.map((v) => (typeof v === 'number' && Number.isFinite(v) ? v : 0));
  const max = Math.max(1, ...values);
  return (
    <div className="tw-bars" role="img" aria-label={`bar chart in ${unit}`}>
      {values.map((v, i) => (
        <div key={i} className="tw-bar" title={`${v.toFixed(1)} ${unit}`}>
          <i style={{ height: `${(100 * v) / max}%` }} className={ref_ && v > ref_ * 1.5 ? 'slow' : ''} />
          {labels && <small>{labels[i]}</small>}
        </div>
      ))}
    </div>
  );
}
