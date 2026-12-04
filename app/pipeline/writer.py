"""Database writer: a background thread that stores samples, per-second aggregates, events and gateway health.

- Never blocks the collector: `put_*` only appends to a bounded queue.
- Writes in batches (every FLUSH_S) with execute_values.
- Creates the daily partition of `samples` on demand; drops partitions older than the retention.
- If PostgreSQL is unreachable it keeps buffering up to MAX_BACKLOG items, then drops the oldest and counts them
  (reported as `dropped` in gateway health), and reconnects every RETRY_S.
"""
import collections
import datetime as dt
import logging
import threading
import time

import psycopg2
from psycopg2.extras import Json, execute_values

from app.db.migrate import migrate

LOG = logging.getLogger('twin.writer')
FLUSH_S = 0.5
RETRY_S = 5.0
MAX_BACKLOG = 500_000      # ~80 min of 100 Hz samples
RETENTION_CHECK_S = 3600


def _ts(epoch):
    return dt.datetime.fromtimestamp(epoch, dt.timezone.utc)


class SecondAggregator:
    """Folds samples into one row per robot per second; emits a row when the second is complete."""

    def __init__(self):
        self.current = {}

    def add(self, s):
        sec = int(s.t)
        key = s.robot_id
        cur = self.current.get(key)
        done = None
        if cur and cur['sec'] != sec:
            done = self._row(cur)
            cur = None
        if cur is None:
            cur = self.current[key] = {'sec': sec, 'robot_id': s.robot_id, 'source': s.source, 'n': 0,
                                       'qd_max': [0.0] * 6, 'v_sum': 0.0, 'v_max': 0.0}
        cur['n'] += 1
        cur['q'], cur['tcp'], cur['status'], cur['program'] = s.q, s.tcp, s.status, s.program
        if s.qd:
            cur['qd_max'] = [max(a, abs(b)) for a, b in zip(cur['qd_max'], s.qd)]
        v = s.tcp_speed or 0.0
        cur['v_sum'] += v
        cur['v_max'] = max(cur['v_max'], v)
        return done

    @staticmethod
    def _row(c):
        return (_ts(c['sec']), c['robot_id'], c['source'], c['n'], c['q'], [round(x, 3) for x in c['qd_max']], c['tcp'],
                round(c['v_sum'] / c['n'], 2), round(c['v_max'], 2), c['status'], c['program'])


class Writer:
    def __init__(self, dsn, retention_days):
        self.dsn = dsn
        self.retention_days = retention_days
        self.queue = collections.deque()
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.conn = None
        self.partitions = set()
        self.agg = SecondAggregator()
        self.stats = {'connected': False, 'written_samples': 0, 'written_events': 0, 'dropped': 0,
                      'backlog': 0, 'last_error': None, 'last_flush_ms': None, 'migrations': []}
        self._last_retention = 0.0
        self.thread = threading.Thread(target=self._run, name='db-writer', daemon=True)

    # --- producer side (called from the asyncio loop) -------------------------------------------------------------
    def _put(self, item):
        with self.lock:
            self.queue.append(item)
            if len(self.queue) > MAX_BACKLOG:
                self.queue.popleft()
                self.stats['dropped'] += 1

    def put_sample(self, s):
        self._put(('s', s))

    def put_event(self, e):
        self._put(('e', e))

    def put_health(self, row):
        self._put(('h', row))

    def put_robot(self, robot_id, model, name, controller):
        self._put(('r', (robot_id, model, name, controller)))

    # --- thread ---------------------------------------------------------------------------------------------------
    def start(self):
        if not self.dsn:
            self.stats['last_error'] = 'TWIN_DB_DSN not set (run tools/db_setup.py)'
            LOG.warning(self.stats['last_error'])
            return
        self.thread.start()

    def stop(self):
        self.stop_flag.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5)

    def _connect(self):
        self.conn = psycopg2.connect(self.dsn, connect_timeout=3, application_name='ominisight-twin-writer')
        self.stats['migrations'] = migrate(self.conn)
        self.partitions.clear()
        self.stats['connected'] = True
        self.stats['last_error'] = None
        LOG.info('database connected; migrations applied now: %s', self.stats['migrations'] or 'none')

    def _run(self):
        while not self.stop_flag.is_set():
            if self.conn is None:
                try:
                    self._connect()
                except Exception as error:  # noqa: BLE001 - keep running on any DB problem
                    self._fail(error)
                    self.stop_flag.wait(RETRY_S)
                    continue
            self.stop_flag.wait(FLUSH_S)
            try:
                self._flush()
                if time.time() - self._last_retention > RETENTION_CHECK_S:
                    self._retention()
            except Exception as error:  # noqa: BLE001
                self._fail(error)
        try:
            if self.conn is not None:
                self._flush()
        except Exception as error:  # noqa: BLE001
            self._fail(error)

    def _fail(self, error):
        self.stats['connected'] = False
        self.stats['last_error'] = f'{type(error).__name__}: {str(error).strip()[:200]}'
        LOG.warning('database: %s', self.stats['last_error'])
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:  # noqa: BLE001
                pass
        self.conn = None

    def _take(self):
        with self.lock:
            items = list(self.queue)
            self.queue.clear()
        return items

    def _requeue(self, items):
        with self.lock:
            self.queue.extendleft(reversed(items))

    def _flush(self):
        items = self._take()
        self.stats['backlog'] = 0
        if not items:
            return
        t0 = time.perf_counter()
        samples, aggs, events, health, robots = [], [], [], [], []
        for kind, item in items:
            if kind == 's':
                samples.append(item)
            elif kind == 'e':
                events.append(item)
            elif kind == 'h':
                health.append(item)
            elif kind == 'r':
                robots.append(item)
        try:
            with self.conn.cursor() as cur:
                for day in {dt.datetime.fromtimestamp(s.t, dt.timezone.utc).date() for s in samples}:
                    self._ensure_partition(cur, day)
                if robots:
                    execute_values(cur, 'INSERT INTO robots (robot_id, model, name, controller) VALUES %s '
                                        'ON CONFLICT (robot_id) DO UPDATE SET model = EXCLUDED.model, name = EXCLUDED.name, '
                                        'controller = EXCLUDED.controller', robots)
                if samples:
                    execute_values(cur, 'INSERT INTO samples (t, robot_id, source, q, qd, tcp, tcp_speed, override, mode, '
                                        'status, program, line, dio) VALUES %s',
                                   [(_ts(s.t), s.robot_id, s.source, s.q, s.qd, s.tcp, s.tcp_speed, s.override, s.mode,
                                     s.status, s.program, s.line, s.dio) for s in samples], page_size=1000)
                    for s in samples:
                        row = self.agg.add(s)
                        if row:
                            aggs.append(row)
                if aggs:
                    execute_values(cur, 'INSERT INTO samples_1s (t, robot_id, source, n, q, qd_max, tcp, tcp_speed_avg, '
                                        'tcp_speed_max, status, program) VALUES %s ON CONFLICT (robot_id, t) DO NOTHING', aggs)
                if events:
                    execute_values(cur, 'INSERT INTO events (t, robot_id, source, type, code, message, data) VALUES %s',
                                   [(_ts(e.t), e.robot_id, e.source, e.type, e.code, e.message, Json(e.data)) for e in events])
                if health:
                    execute_values(cur, 'INSERT INTO gateway_health (t, robot_id, source, channel, rate_hz, jitter_ms, '
                                        'missed, backlog, dropped) VALUES %s ON CONFLICT DO NOTHING', health)
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            self._requeue(items)
            self.agg = SecondAggregator()  # rows of a failed batch are rebuilt on retry; partial second may repeat
            raise
        self.stats['written_samples'] += len(samples)
        self.stats['written_events'] += len(events)
        self.stats['last_flush_ms'] = round((time.perf_counter() - t0) * 1000, 1)

    def _ensure_partition(self, cur, day):
        if day in self.partitions:
            return
        name = f"samples_{day:%Y%m%d}"
        start, end = day, day + dt.timedelta(days=1)
        cur.execute(f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF samples FOR VALUES FROM (%s) TO (%s)",
                    (f'{start} 00:00:00+00', f'{end} 00:00:00+00'))
        self.partitions.add(day)

    def _retention(self):
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=self.retention_days)).date()
        with self.conn.cursor() as cur:
            cur.execute("SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
                        "JOIN pg_class p ON p.oid = i.inhparent WHERE p.relname = 'samples'")
            for (name,) in cur.fetchall():
                try:
                    day = dt.datetime.strptime(name[len('samples_'):], '%Y%m%d').date()
                except ValueError:
                    continue
                if day < cutoff:
                    cur.execute(f'DROP TABLE {name}')
                    self.partitions.discard(day)
                    LOG.info('retention: dropped %s', name)
        self.conn.commit()
        self._last_retention = time.time()

    def backlog(self):
        with self.lock:
            return len(self.queue)


def health_row(robot_id, source, channel, stats, backlog, dropped):
    return (_ts(time.time()).replace(microsecond=0), robot_id, source, channel, stats.get('rate_hz'),
            stats.get('jitter_ms'), stats.get('missed', 0), backlog, dropped)

