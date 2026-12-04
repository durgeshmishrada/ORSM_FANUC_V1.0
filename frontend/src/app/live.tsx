/* eslint-disable react-refresh/only-export-components */
// One live WebSocket per signed-in browser tab, shared by every page: samples, events, health and the robot connection.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { getAccessToken, useSession } from './session';

export interface RobotInfo {
  model: string; axes: string[]; limits: number[][]; drawn_j3_limits: number[]; max_speed: number[];
  origins: number[][]; axis_vectors: number[][]; flange: number[]; world_z: number; signals: Record<string, string>;
}
export interface Sample {
  t: number; robot_id: string; source: string; q: number[]; qd: number[] | null; tcp: number[] | null;
  tcp_speed: number | null; override: number | null; mode: string | null; status: string | null; program: string | null;
  line: number | null; dio: number; registers: Record<string, number>;
}
export interface RobotEvent { t: number; type: string; code: string | null; message: string | null; source: string; data: Record<string, unknown> }
export interface Connection {
  state: 'disconnected' | 'connecting' | 'receiving' | 'no_data' | 'failed'; model: string | null; model_name: string | null;
  ip: string | null; channels: Record<string, boolean>; since: number | null; error: string | null; source: string | null;
  robot_id: string | null; reads?: number | null; read_error?: string | null; position_channel?: string | null;
  last_sample_age_s: number | null; by: string | null;
}
export interface Health {
  rate_hz?: number; jitter_ms?: number | null; missed?: number; clients?: number;
  db?: { connected: boolean; backlog: number; dropped: number; written_samples: number; last_error: string | null; last_flush_ms: number | null };
}

interface LiveValue {
  socket: 'connecting' | 'open' | 'closed';
  robot: RobotInfo | null;
  connection: Connection | null;
  health: Health;
  events: RobotEvent[];
  latest: Sample | null;                 // refreshed ~10x per second for panels
  sampleRef: React.MutableRefObject<Sample | null>;   // newest sample, every frame (3D view)
  historyRef: React.MutableRefObject<{ t: number; qd: number[] }[]>;   // 30 s of joint speeds (chart)
  setConnection: (c: Connection) => void;
}

const LiveContext = createContext<LiveValue | null>(null);

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const { user } = useSession();
  const [socket, setSocket] = useState<LiveValue['socket']>('closed');
  const [robot, setRobot] = useState<RobotInfo | null>(null);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [health, setHealth] = useState<Health>({});
  const [events, setEvents] = useState<RobotEvent[]>([]);
  const [latest, setLatest] = useState<Sample | null>(null);
  const sampleRef = useRef<Sample | null>(null);
  const historyRef = useRef<{ t: number; qd: number[] }[]>([]);

  useEffect(() => {
    if (!user) return;
    let ws: WebSocket | null = null;
    let retry: number | undefined;
    let closed = false;
    const open = () => {
      const token = getAccessToken() ?? '';
      ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/live?token=${encodeURIComponent(token)}`);
      setSocket('connecting');
      ws.onopen = () => setSocket('open');
      ws.onclose = () => {
        setSocket('closed');
        if (!closed) retry = window.setTimeout(open, 1500);
      };
      ws.onmessage = (message) => {
        const data = JSON.parse(message.data);
        if (data.kind === 'sample') {
          sampleRef.current = data;
          const h = historyRef.current;
          h.push({ t: data.t, qd: data.qd ?? [0, 0, 0, 0, 0, 0] });
          while (h.length && h[0].t < data.t - 30) h.shift();
        } else if (data.kind === 'event') {
          if (data.type !== 'io_change') setEvents((list) => [data, ...list].slice(0, 200));
        } else if (data.kind === 'health') {
          setHealth(data);
          if (data.connection) setConnection(data.connection);
        } else if (data.kind === 'connection') {
          setConnection(data);
          if (data.state === 'connecting') { sampleRef.current = null; historyRef.current = []; setEvents([]); }
        } else if (data.kind === 'hello') {
          setRobot(data.robot);
          setConnection(data.connection);
          if (data.health?.t) setHealth(data.health);
          historyRef.current = data.recent_samples.map((s: Sample) => ({ t: s.t, qd: s.qd ?? [0, 0, 0, 0, 0, 0] }));
          sampleRef.current = data.recent_samples.length ? data.recent_samples[data.recent_samples.length - 1] : null;
          setEvents([...data.recent_events].filter((e: RobotEvent) => e.type !== 'io_change').reverse());
        }
      };
    };
    open();
    const tick = window.setInterval(() => setLatest(sampleRef.current), 100);
    return () => {
      closed = true;
      window.clearTimeout(retry);
      window.clearInterval(tick);
      ws?.close();
    };
  }, [user]);

  const set = useCallback((c: Connection) => setConnection(c), []);
  const value = useMemo(() => ({ socket, robot, connection, health, events, latest, sampleRef, historyRef, setConnection: set }),
    [socket, robot, connection, health, events, latest, set]);
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveValue {
  const value = useContext(LiveContext);
  if (!value) throw new Error('useLive must be used inside LiveProvider');
  return value;
}

/** Is the newest sample recent enough to be shown as live? Stale data is never shown as live. */
export function isFresh(sample: Sample | null, maxAgeS = 3): boolean {
  return Boolean(sample && Date.now() / 1000 - sample.t < maxAgeS);
}

export const SOURCE_LABEL: Record<string, string> = { live: 'LIVE', roboguide: 'ROBOGUIDE', simulated: 'SIMULATED', replay: 'REPLAY' };
