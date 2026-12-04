import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpen, Download, Search, Sparkles, X } from 'lucide-react';
import AppShell from '../../app/AppShell';
import { useSession } from '../../app/session';
import api from '../../lib/axios';

interface Recorded {
  t: string; robot_id: string; source: string; code: string; message: string; severity: string | null;
  cleared: string | null; duration_s: number | null; in_manual: boolean; manual_title: string | null;
}
interface Top { code: string; title: string; count: number; stop_s: number; in_manual: boolean; last: string }
interface CodeRow {
  code: string; title: string; explanation: string; actions: string[]; notes: string[]; see_also: string[]; related: string[];
  document: string; page: number | null; origin: string; simple_text: string | null; simple_model: string | null;
  actions_from?: string; history: Top[];
}
interface AuditRow { t: string; kind: string; action: string; actor: string | null; target: string | null; robot_id: string | null; detail: string | null }

type Tab = 'recorded' | 'manual' | 'audit';
const RANGES: [number, string][] = [[1, 'Last hour'], [8, 'Last 8 h'], [24, 'Last 24 h'], [168, 'Last 7 days'], [720, 'Last 30 days']];
const clock = (iso: string) => new Date(iso).toLocaleString([], { hour12: false, month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
const dur = (s: number | null) => (s === null ? '—' : s < 60 ? `${s.toFixed(0)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);

/** Alarms the robot raised (with cause and remedy from the manual), the manual itself, and the audit trail. */
export default function AlarmsPage() {
  const [tab, setTab] = useState<Tab>('recorded');
  const [hours, setHours] = useState(24);
  const [open, setOpen] = useState<string | null>(null);
  const actions = tab !== 'manual' && (
    <select className="o-select" value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Time range">
      {RANGES.map(([h, l]) => <option key={h} value={h}>{l}</option>)}
    </select>
  );
  return (
    <AppShell title="Alarms & audit trail" actions={actions}>
      <div className="o-tabs" role="tablist">
        {([['recorded', 'Robot alarms'], ['manual', 'Alarm manual'], ['audit', 'Audit trail']] as [Tab, string][]).map(([k, l]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={`o-tab${tab === k ? ' o-tab-active' : ''}`} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      <div className={open ? 'tw-al-split' : ''}>
        <div>
          {tab === 'recorded' && <RecordedTab hours={hours} onOpen={setOpen} />}
          {tab === 'manual' && <ManualTab onOpen={setOpen} />}
          {tab === 'audit' && <AuditTab hours={hours} onOpen={setOpen} />}
        </div>
        {open && <AlarmCard code={open} onClose={() => setOpen(null)} onOpen={setOpen} />}
      </div>
    </AppShell>
  );
}

function RecordedTab({ hours, onOpen }: { hours: number; onOpen: (c: string) => void }) {
  const q = useQuery({
    queryKey: ['alarms-recorded', hours], refetchInterval: 10000,
    queryFn: async () => (await api.get<{ alarms: Recorded[]; top: Top[] }>('/alarms/recorded', { params: { hours } })).data,
  });
  if (q.isLoading) return <div className="o-empty">Loading…</div>;
  if (q.isError || !q.data) return <div className="o-empty o-empty-bad">Could not load the alarms.</div>;
  if (!q.data.alarms.length) return <div className="o-empty">No alarms recorded in this period.</div>;
  const simulated = q.data.alarms.some((a) => a.source === 'simulated');
  return (
    <div className="tw-mes">
      {simulated && <div className="tw-muted">Some alarms come from the simulator (source "simulated"), not from a real robot.</div>}
      <section className="o-panel">
        <div className="o-kpi-label">Most frequent alarms</div>
        <table className="o-table tw-table">
          <thead><tr><th>Code</th><th>Title</th><th className="num">Times</th><th className="num">Stopped</th><th>Last</th><th /></tr></thead>
          <tbody>{q.data.top.map((t) => (
            <tr key={t.code}><td><code>{t.code}</code></td><td>{t.title}</td><td className="num">{t.count}</td><td className="num">{dur(t.stop_s)}</td>
              <td>{clock(t.last)}</td><td>{t.in_manual ? <button type="button" className="o-btn o-btn-small" onClick={() => onOpen(t.code)}><BookOpen size={14} aria-hidden="true" /> Cause & fix</button> : <span className="tw-muted">not in manual</span>}</td></tr>
          ))}</tbody>
        </table>
      </section>
      <section className="o-panel">
        <div className="o-kpi-label">All alarms · {q.data.alarms.length}</div>
        <div className="o-table-wrap"><table className="o-table tw-table">
          <thead><tr><th>Raised</th><th>Code</th><th>Message</th><th>Cleared</th><th className="num">Stop</th><th>Source</th><th /></tr></thead>
          <tbody>{q.data.alarms.map((a, i) => (
            <tr key={i}><td>{clock(a.t)}</td><td><code>{a.code}</code></td><td>{a.message}</td>
              <td>{a.cleared ? clock(a.cleared) : <span className="tw-bad">active</span>}</td><td className="num">{dur(a.duration_s)}</td><td>{a.source}</td>
              <td>{a.in_manual && <button type="button" className="o-btn o-btn-small" onClick={() => onOpen(a.code)}>Open</button>}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
    </div>
  );
}

function ManualTab({ onOpen }: { onOpen: (c: string) => void }) {
  const [text, setText] = useState('');
  const q = useQuery({
    queryKey: ['alarm-codes', text],
    queryFn: async () => (await api.get<{ codes: { code: string; title: string; page: number | null; simplified: boolean }[] }>('/alarms/codes', { params: { q: text } })).data,
  });
  return (
    <section className="o-panel">
      <label className="tw-al-search">
        <Search size={16} aria-hidden="true" />
        <input className="o-input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Search code or words, e.g. SRVO-062, battery, collision" aria-label="Search the alarm manual" />
      </label>
      {q.data && <div className="tw-muted">{q.data.codes.length} codes{text ? ' found' : ' in the manual'}</div>}
      <div className="o-table-wrap"><table className="o-table tw-table">
        <thead><tr><th>Code</th><th>Title</th><th className="num">Page</th></tr></thead>
        <tbody>{q.data?.codes.map((c) => (
          <tr key={c.code} className="tw-al-row" onClick={() => onOpen(c.code)} tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && onOpen(c.code)}>
            <td><code>{c.code}</code></td><td>{c.title}</td><td className="num">{c.page ?? '—'}</td></tr>
        ))}</tbody>
      </table></div>
    </section>
  );
}

function AuditTab({ hours, onOpen }: { hours: number; onOpen: (c: string) => void }) {
  const [kinds, setKinds] = useState(['app', 'connection', 'alarm', 'robot']);
  const [text, setText] = useState('');
  const q = useQuery({
    queryKey: ['audit', hours, kinds, text], refetchInterval: 15000,
    queryFn: async () => (await api.get<{ rows: AuditRow[] }>('/audit', { params: { hours, kinds: kinds.join(','), q: text } })).data,
  });
  const toggle = (k: string) => setKinds((ks) => (ks.includes(k) ? ks.filter((x) => x !== k) : [...ks, k]));
  const exportCsv = () => {
    const rows = q.data?.rows ?? [];
    const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const csv = ['time,kind,action,who/source,target,robot,detail', ...rows.map((r) => [r.t, r.kind, r.action, r.actor, r.target, r.robot_id, r.detail].map(esc).join(','))].join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = `audit-trail-${new Date().toISOString().slice(0, 16).replace(':', '')}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const LABEL: Record<string, string> = { app: 'Users & sign-in', connection: 'Robot connection', alarm: 'Robot alarms', robot: 'Program / mode' };
  return (
    <section className="o-panel">
      <div className="tw-al-filters">
        {Object.entries(LABEL).map(([k, l]) => (
          <label key={k} className="tw-al-check"><input type="checkbox" checked={kinds.includes(k)} onChange={() => toggle(k)} /> {l}</label>
        ))}
        <input className="o-input tw-al-text" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter text…" aria-label="Filter the audit trail" />
        <button type="button" className="o-btn o-btn-small" onClick={exportCsv} disabled={!q.data?.rows.length}><Download size={14} aria-hidden="true" /> CSV</button>
      </div>
      {q.isError && <div className="o-empty o-empty-bad">Could not load the audit trail.</div>}
      {q.data && !q.data.rows.length && <div className="o-empty">Nothing recorded in this period.</div>}
      {q.data && q.data.rows.length > 0 && (
        <div className="o-table-wrap"><table className="o-table tw-table">
          <thead><tr><th>Time</th><th>Kind</th><th>What</th><th>Who / source</th><th>Target</th><th>Detail</th></tr></thead>
          <tbody>{q.data.rows.map((r, i) => (
            <tr key={i}><td>{clock(r.t)}</td><td>{LABEL[r.kind] ?? r.kind}</td><td>{r.action.replace(/_/g, ' ')}</td><td>{r.actor ?? '—'}</td>
              <td>{r.kind === 'alarm' && r.target ? <button type="button" className="o-link-btn" onClick={() => onOpen(r.target!)}><code>{r.target}</code></button> : r.target ?? '—'}</td>
              <td className="tw-al-detail">{r.detail && r.detail !== '{}' ? r.detail : ''}</td></tr>
          ))}</tbody>
        </table></div>
      )}
      <p className="tw-muted">The audit trail is append-only: entries cannot be changed or deleted from the application.</p>
    </section>
  );
}

function AlarmCard({ code, onClose, onOpen }: { code: string; onClose: () => void; onOpen: (c: string) => void }) {
  const { can } = useSession();
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const q = useQuery({ queryKey: ['alarm-code', code], queryFn: async () => (await api.get<CodeRow>(`/alarms/codes/${encodeURIComponent(code)}`)).data, retry: false });
  const simplify = async (force: boolean) => {
    setBusy(true); setError('');
    try {
      await api.post(`/alarms/codes/${encodeURIComponent(code)}/simplify`, null, { params: { force }, timeout: 150000 });
      await client.invalidateQueries({ queryKey: ['alarm-code', code] });
    } catch (e: unknown) {
      setError((e as { response?: { data?: { detail?: string } } }).response?.data?.detail ?? 'The local AI model did not answer.');
    } finally { setBusy(false); }
  };
  const d = q.data;
  return (
    <aside className="o-panel tw-al-card" aria-label={`Alarm ${code}`}>
      <div className="tw-al-card-head">
        <div><code className="tw-al-code">{code}</code>{d && <h3>{d.title}</h3>}</div>
        <button type="button" className="o-btn o-btn-small" onClick={onClose} aria-label="Close"><X size={14} aria-hidden="true" /></button>
      </div>
      {q.isLoading && <p className="tw-muted">Loading…</p>}
      {q.isError && <p className="tw-bad">{code} is not in the loaded alarm manual.</p>}
      {d && (
        <>
          <section className="tw-al-simple">
            <div className="o-kpi-label"><Sparkles size={14} aria-hidden="true" /> In simple words</div>
            {d.simple_text ? <p className="tw-a-text">{d.simple_text}</p> : <p className="tw-muted">Not written yet.</p>}
            <div className="tw-muted">
              {d.simple_text ? `Reworded by the local AI (${d.simple_model}) from the manual text below. Steps and warnings are checked against the manual.` : ''}
              {' '}
              {!d.simple_text && <button type="button" className="o-btn o-btn-small" disabled={busy} onClick={() => simplify(false)}>{busy ? 'Writing…' : 'Write in simple words'}</button>}
              {d.simple_text && can('alarms.edit') && <button type="button" className="o-link-btn" disabled={busy} onClick={() => simplify(true)}>{busy ? 'Writing…' : 'Rewrite'}</button>}
            </div>
            {error && <p className="tw-bad">{error}</p>}
          </section>
          <section>
            <div className="o-kpi-label">From the manual{d.page ? ` · page ${d.page}` : ''}{d.origin === 'admin' ? ' · corrected by an admin' : ''}</div>
            <p><strong>Cause:</strong> {d.explanation || '—'}</p>
            {d.actions.length > 0 && <><strong>Remedy{d.actions_from ? ` (from ${d.actions_from})` : ''}:</strong><ol>{d.actions.map((a, i) => <li key={i}>{a}</li>)}</ol></>}
            {d.notes.map((n, i) => <p key={i} className="tw-al-note">{n}</p>)}
            {[...d.related, ...d.see_also].length > 0 && (
              <p>See also: {[...d.related, ...d.see_also].map((c) => <button key={c} type="button" className="o-link-btn" onClick={() => onOpen(c)}><code>{c}</code></button>)}</p>
            )}
            <p className="tw-muted">{d.document}</p>
          </section>
          <section>
            <div className="o-kpi-label">On this robot · last 30 days</div>
            {d.history.length ? <p>{d.history[0].count} time(s), stopped {dur(d.history[0].stop_s)} in total, last {clock(d.history[0].last)}.</p> : <p className="tw-muted">Not recorded.</p>}
          </section>
        </>
      )}
    </aside>
  );
}
