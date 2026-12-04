import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Bot, Send, ShieldCheck } from 'lucide-react';
import AppShell from '../../app/AppShell';
import api from '../../lib/axios';

interface Answer { answer: string; facts: unknown; model: string | null; seconds: number; refused?: boolean; intent?: string }
interface Turn { q: string; a?: Answer; error?: string }

const EXAMPLES = [
  'What is the robot doing right now?',
  'How many alarms in the last 8 hours, and how long was it stopped?',
  'Which joint works hardest?',
  'Summarise the last shift for the robot.',
];

/** The AI assistant: answers from recorded robot data only, with a local model; it can't change anything. */
export default function AssistantPage() {
  const status = useQuery({ queryKey: ['agent-status'], queryFn: async () => (await api.get<{ model: string | null }>('/agent/status')).data, refetchInterval: 30000 });
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [turns]);

  const ask = async (question: string) => {
    if (!question.trim() || busy) return;
    setBusy(true);
    setText('');
    const history = turns.filter((t) => t.a && !t.a.refused).slice(-3).map((t) => ({ q: t.q, a: t.a!.answer }));
    setTurns((t) => [...t, { q: question }]);
    try {
      const res = await api.post<Answer>('/agent/ask', { question, hours: 8, history }, { timeout: 180000 });
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, a: res.data } : x)));
    } catch {
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: 'No answer from the server.' } : x)));
    } finally {
      setBusy(false);
    }
  };

  const badge = status.data?.model ? `Local model · ${status.data.model}` : 'Local model not running';
  return (
    <AppShell title="AI Assistant" actions={<span className={`o-badge ${status.data?.model ? 'tw-ok' : 'tw-off'}`}>{badge}</span>}>
      <div className="tw-chat">
        <div className="tw-chat-log">
          {turns.length === 0 && (
            <div className="tw-chat-empty">
              <Bot size={36} aria-hidden="true" />
              <h2>Ask about the robot</h2>
              <p className="tw-muted"><ShieldCheck size={14} aria-hidden="true" /> Answers come from the recorded robot data, on this PC, offline. The assistant only reads: it cannot move, start or change anything.</p>
              <div className="tw-chat-examples">{EXAMPLES.map((e) => <button key={e} type="button" className="o-btn o-btn-small" onClick={() => ask(e)}>{e}</button>)}</div>
            </div>
          )}
          {turns.map((t, i) => (
            <div key={i} className="tw-turn">
              <div className="tw-q">{t.q}</div>
              <div className={`tw-a${t.a?.refused ? ' tw-refused' : ''}`}>
                {!t.a && !t.error && <span className="tw-muted">Thinking…</span>}
                {t.error && <span className="tw-bad">{t.error}</span>}
                {t.a && (
                  <>
                    <p className="tw-a-text">{t.a.answer}</p>
                    <div className="tw-a-meta">{t.a.model ? `${t.a.model} · ${t.a.seconds} s` : 'instant reply'}</div>
                    {t.a.facts !== null && t.a.facts !== undefined && (
                      <details><summary>Data used for this answer</summary><pre>{JSON.stringify(t.a.facts, null, 2)}</pre></details>
                    )}
                  </>
                )}
              </div>
            </div>
          ))}
          <div ref={endRef} />
        </div>
        <form className="tw-chat-input" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
          <input className="o-input o-input-lg" value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask about the robot, its alarms, cycles or joints…" maxLength={1000} />
          <button type="submit" className="o-btn o-btn-primary" disabled={busy || !text.trim()}><Send size={16} aria-hidden="true" /> Ask</button>
        </form>
      </div>
    </AppShell>
  );
}
