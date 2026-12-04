"""MES view of one robot, computed from stored data only (samples_1s + events). Nothing is estimated or filled in:
where the robot does not report a value (e.g. no cycle signal configured yet) the result says so.
"""
import statistics

from app.db import pool

MOVING_MM_S = 1.0      # TCP faster than this in a second = moving


def summary(robot_id, hours=8.0):
    hours = max(0.25, min(float(hours), 24 * 7))
    with pool.cursor() as cur:
        cur.execute("""
            SELECT count(*) AS data_s,
                   count(*) FILTER (WHERE tcp_speed_max > %(mv)s) AS moving_s,
                   coalesce(sum(tcp_speed_avg), 0) AS path_mm,
                   max(tcp_speed_max) AS tcp_peak,
                   avg(tcp_speed_avg) FILTER (WHERE tcp_speed_max > %(mv)s) AS tcp_avg_moving,
                   min(t) AS first_t, max(t) AS last_t,
                   array_agg(DISTINCT source) AS sources
            FROM samples_1s WHERE robot_id = %(r)s AND t > now() - make_interval(secs => %(s)s)""",
                    {'r': robot_id, 's': hours * 3600, 'mv': MOVING_MM_S})
        totals = cur.fetchone()
        cur.execute("""
            SELECT coalesce(status, 'not reported') AS status, count(*) AS seconds
            FROM samples_1s WHERE robot_id = %(r)s AND t > now() - make_interval(secs => %(s)s)
            GROUP BY 1 ORDER BY 2 DESC""", {'r': robot_id, 's': hours * 3600})
        status_time = cur.fetchall()
        cur.execute("""
            SELECT date_trunc('hour', t) AS hour, count(*) AS data_s,
                   count(*) FILTER (WHERE tcp_speed_max > %(mv)s) AS moving_s
            FROM samples_1s WHERE robot_id = %(r)s AND t > now() - make_interval(secs => %(s)s)
            GROUP BY 1 ORDER BY 1""", {'r': robot_id, 's': hours * 3600, 'mv': MOVING_MM_S})
        hourly = cur.fetchall()
        cur.execute("""
            SELECT t, (data->>'duration_s')::float AS duration_s, data->>'cycle' AS cycle
            FROM events WHERE robot_id = %(r)s AND type = 'cycle_end' AND t > now() - make_interval(secs => %(s)s)
            ORDER BY t""", {'r': robot_id, 's': hours * 3600})
        cycles = cur.fetchall()
        cur.execute("""
            SELECT t, type, code, message, source FROM events
            WHERE robot_id = %(r)s AND type IN ('alarm', 'alarm_clear') AND t > now() - make_interval(secs => %(s)s)
            ORDER BY t""", {'r': robot_id, 's': hours * 3600})
        alarm_rows = cur.fetchall()
        cur.execute("""
            SELECT array_agg(m ORDER BY i) AS peak FROM (
              SELECT i, max(abs(qd_max[i])) AS m FROM samples_1s, generate_series(1, 6) AS i
              WHERE robot_id = %(r)s AND t > now() - make_interval(secs => %(s)s) GROUP BY i) x""",
                    {'r': robot_id, 's': hours * 3600})
        peak = cur.fetchone()['peak']

    durations = [c['duration_s'] for c in cycles if c['duration_s']]
    alarms, open_alarms = [], {}
    for row in alarm_rows:
        if row['type'] == 'alarm':
            entry = {'t': row['t'].isoformat(), 'code': row['code'], 'message': row['message'], 'cleared': None,
                     'duration_s': None, 'source': row['source']}
            alarms.append(entry)
            open_alarms[row['code']] = (entry, row['t'])
        elif row['code'] in open_alarms:
            entry, started = open_alarms.pop(row['code'])
            entry['cleared'] = row['t'].isoformat()
            entry['duration_s'] = round((row['t'] - started).total_seconds(), 1)
    stop_s = sum(a['duration_s'] or 0 for a in alarms)
    status_map = {r['status']: r['seconds'] for r in status_time}
    known = sum(v for k, v in status_map.items() if k != 'not reported')
    data_s = totals['data_s'] or 0
    return {
        'robot_id': robot_id, 'hours': hours, 'sources': [s for s in (totals['sources'] or []) if s],
        'first_t': totals['first_t'].isoformat() if totals['first_t'] else None,
        'last_t': totals['last_t'].isoformat() if totals['last_t'] else None,
        'data_seconds': data_s,
        'coverage_pct': round(100 * data_s / (hours * 3600), 1),
        'moving_seconds': totals['moving_s'] or 0,
        'tcp_speed_peak_mm_s': round(totals['tcp_peak'], 1) if totals['tcp_peak'] is not None else None,
        'tcp_speed_avg_moving_mm_s': round(totals['tcp_avg_moving'], 1) if totals['tcp_avg_moving'] is not None else None,
        'moving_pct': round(100 * (totals['moving_s'] or 0) / data_s, 1) if data_s else None,
        'path_m': round(float(totals['path_mm']) / 1000, 1),
        'status_time': status_time,
        'availability_pct': round(100 * status_map.get('running', 0) / known, 1) if known else None,
        'cycles': {'count': len(cycles), 'median_s': round(statistics.median(durations), 2) if durations else None,
                   'best_s': round(min(durations), 2) if durations else None,
                   'mean_s': round(statistics.fmean(durations), 2) if durations else None,
                   'last': [{'t': c['t'].isoformat(), 'duration_s': c['duration_s']} for c in cycles if c['duration_s']][-60:],
                   'note': None if cycles else 'No cycle signal received yet (configure the cycle-done signal for this cell).'},
        'alarms': alarms[-100:], 'alarm_count': len(alarms), 'stop_seconds': round(stop_s, 1),
        'hourly': [{'hour': h['hour'].isoformat(), 'data_s': h['data_s'], 'moving_s': h['moving_s']} for h in hourly],
        'peak_joint_speed': [round(v, 1) if v is not None else None for v in (peak or [])],
    }


# --- production forecast -----------------------------------------------------------------------------------------------
HORIZONS = {'30m': (0.5, 'next 30 min'), '1h': (1.0, 'next hour'), '3h': (3.0, 'next 3 hours'),
            'shift': (8.0, 'next shift (8 h)'), 'day': (24.0, 'next 24 hours')}


def forecast(robot_id, horizon='1h', points=40):
    """Parts expected in the horizon, from the recent cycle rate.
    Method: rate = completed cycles / recorded time in the basis window (the last 1-8 h, as long as the horizon); that
    already contains the stops and alarms of that window. Expected = rate x horizon. 80 % range: Poisson spread of the
    count plus the uncertainty of the measured rate (z = 1.28). Assumes one part per cycle and that the robot keeps
    working as in the basis window. A forecast, not a measurement."""
    import datetime as dt
    import math
    horizon_h, label = HORIZONS.get(horizon, HORIZONS['1h'])
    basis_h = min(max(horizon_h, 1.0), 8.0)
    with pool.cursor() as cur:
        cur.execute("""SELECT count(*) AS recorded_s, max(t) AS last_t, array_agg(DISTINCT source) AS sources
                       FROM samples_1s WHERE robot_id = %(r)s AND t > now() - make_interval(secs => %(b)s)""",
                    {'r': robot_id, 'b': basis_h * 3600})
        rec = cur.fetchone()
        cur.execute("""SELECT t FROM events WHERE robot_id = %(r)s AND type = 'cycle_end'
                       AND t > now() - make_interval(secs => %(w)s) ORDER BY t""",
                    {'r': robot_id, 'w': max(basis_h, horizon_h) * 3600})
        cycle_times = [r['t'] for r in cur.fetchall()]
        cur.execute('SELECT now() AS now')
        now = cur.fetchone()['now']
    recorded_h = (rec['recorded_s'] or 0) / 3600
    basis_start = now - dt.timedelta(hours=basis_h)
    n = sum(1 for t in cycle_times if t > basis_start)
    base = {'robot_id': robot_id, 'horizon': horizon, 'label': label, 'horizon_h': horizon_h, 'basis_h': basis_h,
            'recorded_h': round(recorded_h, 2), 'cycles_basis': n, 'now': now.isoformat(),
            'sources': [s for s in (rec['sources'] or []) if s]}
    if recorded_h < 10 / 60 or n < 3:
        return {**base, 'ok': False,
                'reason': f'Not enough recent production to forecast: {n} cycles in {recorded_h * 60:.0f} min of '
                          f'recorded data in the last {basis_h:g} h (needs 3 cycles and 10 min).'}
    rate = n / recorded_h                                             # cycles per recorded hour
    past_start = now - dt.timedelta(hours=horizon_h)
    step = horizon_h / points
    actual = []
    for i in range(points + 1):
        t = past_start + dt.timedelta(hours=i * step)
        actual.append({'t': t.isoformat(), 'n': sum(1 for c in cycle_times if past_start < c <= t)})
    done = actual[-1]['n']
    fc = []
    for i in range(points + 1):
        h = i * step
        mean = rate * h
        spread = 1.28 * math.sqrt(mean + (h / recorded_h) ** 2 * n) if h else 0.0
        fc.append({'t': (now + dt.timedelta(hours=h)).isoformat(), 'mean': round(done + mean, 1),
                   'low': round(done + max(0.0, mean - spread), 1), 'high': round(done + mean + spread, 1)})
    expected = fc[-1]
    stale_min = (now - rec['last_t']).total_seconds() / 60 if rec['last_t'] else None
    notes = [f'Based on {n} cycles in {recorded_h:.1f} h of recorded data (last {basis_h:g} h), stops and alarms included.',
             'Assumes one part per cycle and that the robot keeps working the same way.']
    if recorded_h < horizon_h / 4:
        notes.append(f'Only {recorded_h * 60:.0f} min of data for a {label} forecast: treat it as a rough guide.')
    if stale_min is not None and stale_min > 5:
        notes.append(f'The robot has sent no data for {stale_min:.0f} min: the forecast assumes it restarts now.')
    if base['sources'] and set(base['sources']) <= {'simulated'}:
        notes.append('Based on simulated data.')
    return {**base, 'ok': True, 'rate_per_h': round(rate, 1), 'done_in_past_window': done,
            'expected': {'mean': round(expected['mean'] - done), 'low': math.floor(expected['low'] - done),
                         'high': math.ceil(expected['high'] - done)},
            'actual': actual, 'forecast': fc, 'notes': notes}
