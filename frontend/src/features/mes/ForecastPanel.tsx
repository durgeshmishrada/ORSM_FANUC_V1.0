import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import api from '../../lib/axios';

interface Forecast {
  ok: boolean; reason?: string; horizon: string; label?: string; horizon_h?: number; basis_h?: number; recorded_h?: number;
  rate_per_h?: number; done_in_past_window?: number; now?: string; sources?: string[];
  expected?: { mean: number; low: number; high: number };
  actual?: { t: string; n: number }[]; forecast?: { t: string; mean: number; low: number; high: number }[]; notes?: string[];
}

const HORIZONS: [string, string][] = [['30m', 'Next 30 min'], ['1h', 'Next hour'], ['3h', 'Next 3 hours'], ['shift', 'Next shift (8 h)'], ['day', 'Next 24 hours']];
const hhmm = (iso: string) => new Date(iso).toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit' });

/** Production forecast: parts made in the same time window behind us (solid) and expected ahead (dashed, 80 % range). */
export default function ForecastPanel() {
  const [horizon, setHorizon] = useState('1h');
  const q = useQuery({
    queryKey: ['forecast', horizon], refetchInterval: 30000,
    queryFn: async () => (await api.get<Forecast>('/mes/forecast', { params: { horizon } })).data,
  });
  const f = q.data;
  return (
    <section className="o-panel tw-fc">
      <div className="tw-fc-head">
        <div className="o-kpi-label">Production forecast · parts</div>
        <select className="o-select" value={horizon} onChange={(e) => setHorizon(e.target.value)} aria-label="Forecast horizon">
          {HORIZONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      {q.isLoading && <p className="tw-muted">Loading…</p>}
      {q.isError && <p className="tw-bad">Could not load the forecast.</p>}
      {f && !f.ok && <p className="tw-muted">{f.reason}</p>}
      {f?.ok && f.expected && f.actual && f.forecast && (
        <>
          <div className="tw-fc-stats">
            <div><span className="o-kpi-label">Expected · {f.label}</span><span className="o-kpi-big">{f.expected.mean}</span>
              <span className="o-kpi-note">80 % range {f.expected.low} – {f.expected.high} parts</span></div>
            <div><span className="o-kpi-label">Current rate</span><span className="o-kpi-big">{f.rate_per_h}</span><span className="o-kpi-note">parts per hour</span></div>
            <div><span className="o-kpi-label">Made in the last {f.horizon_h! < 1 ? '30 min' : `${f.horizon_h} h`}</span><span className="o-kpi-big">{f.done_in_past_window}</span><span className="o-kpi-note">recorded cycles</span></div>
          </div>
          <Chart f={f} />
          <ul className="tw-fc-notes">{f.notes?.map((n) => <li key={n}>{n}</li>)}<li>A forecast, not a measurement.</li></ul>
        </>
      )}
    </section>
  );
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(720);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, Math.round(e.contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

function Chart({ f }: { f: Forecast }) {
  const [ref, W] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const H = 240, L = 44, R = 70, T = 12, B = 28;
  const actual = f.actual!, fc = f.forecast!;
  const t0 = new Date(actual[0].t).getTime(), t1 = new Date(fc[fc.length - 1].t).getTime();
  const yMax = Math.max(1, ...fc.map((p) => p.high)) * 1.08;
  const x = (iso: string) => L + ((new Date(iso).getTime() - t0) / (t1 - t0)) * (W - L - R);
  const y = (v: number) => T + (1 - v / yMax) * (H - T - B);
  const path = (pts: [number, number][]) => pts.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)},${b.toFixed(1)}`).join('');
  const actualD = path(actual.map((p) => [x(p.t), y(p.n)]));
  const meanD = path(fc.map((p) => [x(p.t), y(p.mean)]));
  const bandD = `${path(fc.map((p) => [x(p.t), y(p.high)]))}${[...fc].reverse().map((p) => `L${x(p.t).toFixed(1)},${y(p.low).toFixed(1)}`).join('')}Z`;
  const ticks = Array.from({ length: 5 }, (_, i) => Math.round((yMax / 1.08) * (i / 4)));
  const xTicks = [actual[0].t, f.now!, fc[fc.length - 1].t];
  const all = [...actual.map((p) => ({ t: p.t, text: `${p.n} made` })), ...fc.slice(1).map((p) => ({ t: p.t, text: `${p.mean} expected (${p.low}–${p.high})` }))];
  const onMove = (e: React.MouseEvent<SVGRectElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - box.left + L;
    let best = 0;
    all.forEach((p, i) => { if (Math.abs(x(p.t) - px) < Math.abs(x(all[best].t) - px)) best = i; });
    setHover(best);
  };
  const last = fc[fc.length - 1];
  const summary = `Made ${f.done_in_past_window} parts in the last window; expected ${f.expected!.mean} more (${f.expected!.low} to ${f.expected!.high}) by ${hhmm(last.t)}.`;
  return (
    <div ref={ref} className="tw-fc-chart">
      <div className="tw-fc-legend" aria-hidden="true">
        <span><i className="tw-fc-key-actual" /> Made (recorded)</span>
        <span><i className="tw-fc-key-fc" /> Forecast</span>
        <span><i className="tw-fc-key-band" /> 80 % range</span>
      </div>
      <svg width={W} height={H} role="img" aria-label={summary}>
        {ticks.map((v) => <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="tw-fc-grid" /><text x={L - 6} y={y(v) + 4} textAnchor="end" className="tw-fc-axis">{v}</text></g>)}
        {xTicks.map((t, i) => <text key={t} x={x(t)} y={H - 8} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} className="tw-fc-axis">{i === 1 ? `now ${hhmm(t)}` : hhmm(t)}</text>)}
        <line x1={x(f.now!)} x2={x(f.now!)} y1={T} y2={H - B} className="tw-fc-now" />
        <path d={bandD} className="tw-fc-band" />
        <path d={actualD} className="tw-fc-actual" />
        <path d={meanD} className="tw-fc-mean" />
        <circle cx={x(f.now!)} cy={y(actual[actual.length - 1].n)} r={4} className="tw-fc-dot" />
        <text x={x(last.t) + 6} y={y(last.mean) + 4} className="tw-fc-label">{last.mean.toFixed(0)}</text>
        {hover !== null && (
          <g pointerEvents="none">
            <line x1={x(all[hover].t)} x2={x(all[hover].t)} y1={T} y2={H - B} className="tw-fc-cross" />
          </g>
        )}
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
      </svg>
      {hover !== null && (
        <div className="tw-fc-tip" style={{ left: Math.min(x(all[hover].t) + 10, W - 190), top: 30 }}>
          <strong>{hhmm(all[hover].t)}</strong> · {all[hover].text}
        </div>
      )}
    </div>
  );
}
