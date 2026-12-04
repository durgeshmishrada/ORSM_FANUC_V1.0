"""Writer against the real PostgreSQL (skipped until tools/db_setup.py has written TWIN_DB_DSN).

Uses its own robot_id and deletes its rows afterwards; it never touches other robots' data.
"""
import time

import psycopg2
import pytest

from app.config import settings
from app.pipeline.contract import Event, Sample
from app.pipeline.writer import Writer, health_row

needs_db = pytest.mark.skipif(not settings.db_dsn, reason='TWIN_DB_DSN not set (run tools/db_setup.py)')
ROBOT = 'pytest-robot'


def cleanup(cur):
    for table in ('samples', 'samples_1s', 'events', 'gateway_health', 'robots'):
        cur.execute(f'DELETE FROM {table} WHERE robot_id = %s', (ROBOT,))


@needs_db
def test_writer_stores_samples_aggregates_events_and_health():
    writer = Writer(settings.db_dsn, retention_days=14)
    writer.start()
    t0 = int(time.time()) - 10
    writer.put_robot(ROBOT, 'FANUC M-20iD/25', 'test', None)
    for k in range(300):                                           # 3 s at 100 Hz
        writer.put_sample(Sample(t=t0 + k / 100, robot_id=ROBOT, source='simulated', q=[k * 0.1, 0, 0, 0, -90, 0],
                                 qd=[10.0, 0, 0, 0, 0, 0], tcp=[1000, 0, 1000, 180, 0, 0], tcp_speed=50.0 + k % 7,
                                 override=100, mode='AUTO', status='running', program='PNS0001', line=3, dio=5))
    writer.put_event(Event(t=t0 + 1, robot_id=ROBOT, source='simulated', type='alarm', code='SIM-001', message='x',
                           data={'severity': 'PAUSE'}))
    writer.put_health(health_row(ROBOT, 'simulated', 'fast', {'rate_hz': 100.0, 'jitter_ms': 0.1}, 0, 0))
    deadline = time.time() + 15
    while time.time() < deadline and (writer.backlog() or writer.stats['written_samples'] < 300):
        time.sleep(0.2)
    writer.stop()
    assert writer.stats['connected'], writer.stats['last_error']

    conn = psycopg2.connect(settings.db_dsn)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT count(*), min(q[1]), max(q[1]) FROM samples WHERE robot_id = %s', (ROBOT,))
            n, q_min, q_max = cur.fetchone()
            assert n == 300 and q_min == 0 and abs(q_max - 29.9) < 1e-3
            # completed seconds are aggregated (the last, still-open second is not written yet)
            cur.execute('SELECT count(*), sum(n), max(tcp_speed_max) FROM samples_1s WHERE robot_id = %s', (ROBOT,))
            seconds, aggregated, vmax = cur.fetchone()
            assert seconds == 2 and aggregated == 200 and vmax == 56
            cur.execute("SELECT code, data->>'severity' FROM events WHERE robot_id = %s", (ROBOT,))
            assert cur.fetchall() == [('SIM-001', 'PAUSE')]
            cur.execute('SELECT rate_hz FROM gateway_health WHERE robot_id = %s', (ROBOT,))
            assert cur.fetchone()[0] == 100
            cur.execute("SELECT count(*) FROM pg_inherits i JOIN pg_class p ON p.oid = i.inhparent WHERE p.relname = 'samples'")
            assert cur.fetchone()[0] >= 1                                  # daily partition exists
            cleanup(cur)
        conn.commit()
    finally:
        conn.close()


def test_writer_survives_unreachable_database():
    writer = Writer('postgresql://nobody:wrong@127.0.0.1:1/none', retention_days=14)
    writer.start()
    writer.put_sample(Sample(t=time.time(), robot_id=ROBOT, source='simulated', q=[0] * 6))
    time.sleep(1.0)
    writer.stop()
    assert not writer.stats['connected'] and writer.stats['last_error']
    assert writer.backlog() == 1                                           # kept, not lost
