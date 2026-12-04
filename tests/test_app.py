"""The whole app in-process (FastAPI TestClient) against the real PostgreSQL: sign-in, roles, robot connection,
live stream, MES summary, users, assistant guard. Creates its own pytest_* users and removes them, and only the rows
recorded during the run (earlier simulator recordings stay). Skipped without TWIN_DB_DSN.
"""
import dataclasses
import os
import time

os.environ['TWIN_AI_WARMUP'] = '0'   # no model load during tests

import pytest
from fastapi.testclient import TestClient

from app import agent, auth, main
from app.config import settings
from app.db import pool

pytestmark = pytest.mark.skipif(not settings.db_dsn, reason='TWIN_DB_DSN not set (run tools/db_setup.py)')
PASSWORD = 'pytest-pass-123'
SIM_ROBOT = 'fanuc-m20id-25@simulator'


@pytest.fixture(scope='module')
def client():
    pool.init()
    with pool.cursor() as cur:
        for name, role in (('pytest_admin', 'admin'), ('pytest_viewer', 'viewer')):
            cur.execute('INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) ON CONFLICT (username) '
                        'DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role, is_active = true',
                        (name, auth.hash_password(PASSWORD), role))
    original = main.settings
    main.settings = dataclasses.replace(settings, allow_simulator=True)
    with pool.cursor() as cur:
        cur.execute('SELECT now() AS t')
        started = cur.fetchone()['t']
    try:
        with TestClient(main.app) as c:
            yield c
    finally:
        main.settings = original
        with pool.cursor() as cur:
            cur.execute("DELETE FROM users WHERE username LIKE 'pytest\\_%'")
            # only what this test run recorded: the user's own simulator recordings stay
            for table in ('samples', 'samples_1s', 'events', 'gateway_health'):
                cur.execute(f'DELETE FROM {table} WHERE robot_id = %s AND t >= %s', (SIM_ROBOT, started))
                cur.execute(f'DELETE FROM {table} WHERE robot_id = %s', ('fanuc-m20id-25@10.255.255.1',))
            cur.execute('DELETE FROM robots WHERE robot_id = %s', ('fanuc-m20id-25@10.255.255.1',))
            cur.execute("SET LOCAL twin.audit_purge = 'on'")      # the audit log is append-only; tests purge their own rows
            cur.execute("DELETE FROM audit_log WHERE actor LIKE 'pytest\\_%' OR target LIKE 'pytest\\_%' OR actor = 'nobody'")
            cur.execute("DELETE FROM robot_connections WHERE username LIKE 'pytest\\_%'")


def login(client, username, password=PASSWORD):
    return client.post('/api/auth/token', content=f'username={username}&password={password}',
                       headers={'Content-Type': 'application/x-www-form-urlencoded'})


def headers(client, username):
    return {'Authorization': f"Bearer {login(client, username).json()['access_token']}"}


def test_front_end_served_with_spa_routes(client):
    for path in ('/', '/about', '/live', '/mes', '/alarms', '/assistant', '/account'):
        r = client.get(path)
        assert r.status_code == 200 and '<div id="root">' in r.text, path
    for path in ('/logo-dark.png', *[f'/models/fanuc-m20id-25/{n}.dae' for n in ('base', 'j1', 'j2', 'j3', 'j4', 'j5', 'j6')]):
        assert client.get(path).status_code == 200, path
    assert client.get('/../.env').status_code in (200, 404) and 'TWIN_DB_DSN' not in client.get('/../.env').text


def test_sign_in_and_permissions(client):
    assert login(client, 'pytest_admin', 'wrong').status_code == 401
    assert client.get('/api/auth/me').status_code == 401
    me = client.get('/api/auth/me', headers=headers(client, 'pytest_admin')).json()
    assert me['username'] == 'pytest_admin' and 'robot.connect' in me['permissions']
    viewer = headers(client, 'pytest_viewer')
    assert client.get('/api/robot/connection', headers=viewer).status_code == 200
    assert client.post('/api/robot/connect', json={'ip': 'simulator', 'model': 'fanuc-m20id-25'}, headers=viewer).status_code == 403
    assert client.post('/api/agent/ask', json={'question': 'hi'}, headers=viewer).status_code == 403
    assert client.get('/api/users', headers=viewer).status_code == 403


def test_websocket_requires_token(client):
    with pytest.raises(Exception):
        with client.websocket_connect('/ws/live') as ws:
            ws.receive_json()


def test_connect_validation(client):
    h = headers(client, 'pytest_admin')
    assert client.post('/api/robot/connect', json={'ip': 'not an ip!', 'model': 'fanuc-m20id-25'}, headers=h).status_code == 422
    assert client.post('/api/robot/connect', json={'ip': '10.0.0.1', 'model': 'kuka'}, headers=h).status_code == 422
    r = client.post('/api/robot/connect', json={'ip': '10.255.255.1', 'model': 'fanuc-m20id-25'}, headers=h).json()
    assert r['state'] == 'failed' and 'No readable channel' in r['error'] and r['channels']['http'] is False


def test_simulator_connection_streams_and_records(client):
    h = headers(client, 'pytest_admin')
    r = client.post('/api/robot/connect', json={'ip': 'simulator', 'model': 'fanuc-m20id-25'}, headers=h).json()
    assert r['state'] == 'connecting' and r['source'] == 'simulated'
    token = h['Authorization'][7:]
    with client.websocket_connect(f'/ws/live?token={token}') as ws:
        assert ws.receive_json()['kind'] == 'hello'
        t0, kinds, states = time.time(), {}, set()
        while time.time() - t0 < 4.0:
            m = ws.receive_json()
            kinds[m['kind']] = kinds.get(m['kind'], 0) + 1
            if m['kind'] == 'health' and m.get('connection'):
                states.add(m['connection']['state'])
        assert kinds.get('sample', 0) >= 80 and 'receiving' in states, (kinds, states)
    time.sleep(2.5)  # complete seconds are aggregated and flushed
    s = client.get('/api/mes/summary?hours=1', headers=h).json()
    assert s['robot_id'] == SIM_ROBOT and s['data_seconds'] >= 3 and 'simulated' in s['sources']
    assert all(isinstance(c['duration_s'], (int, float)) for c in s['cycles']['last'])   # no empty durations (crashed the MES page)
    assert client.post('/api/robot/disconnect', headers=h).json()['state'] == 'disconnected'


def test_user_admin_guards(client):
    h = headers(client, 'pytest_admin')
    created = client.post('/api/users', json={'username': 'pytest_new', 'password': 'abcdefgh1', 'role': 'operator'}, headers=h)
    assert created.status_code == 201
    assert client.post('/api/users', json={'username': 'pytest_new', 'password': 'abcdefgh1', 'role': 'operator'}, headers=h).status_code == 409
    assert client.post('/api/users', json={'username': 'pytest_x', 'password': 'short', 'role': 'operator'}, headers=h).status_code == 422
    assert login(client, 'pytest_new', 'abcdefgh1').status_code == 200
    uid = created.json()['id']
    assert client.patch(f'/api/users/{uid}', json={'is_active': False}, headers=h).json()['is_active'] is False
    assert login(client, 'pytest_new', 'abcdefgh1').status_code == 401          # switched-off user can't sign in
    me = client.get('/api/auth/me', headers=h).json()
    r = client.patch(f"/api/users/{me['id']}", json={'role': 'viewer'}, headers=h)
    assert r.status_code == 400                                                    # no self-demotion
    # own password change: wrong current refused, right one works
    assert client.post('/api/auth/password', json={'current_password': 'nope', 'new_password': 'newpass123'}, headers=h).status_code == 400
    assert client.post('/api/auth/password', json={'current_password': PASSWORD, 'new_password': 'newpass123'}, headers=h).status_code == 200
    assert login(client, 'pytest_admin', 'newpass123').status_code == 200
    client.post('/api/auth/password', json={'current_password': 'newpass123', 'new_password': PASSWORD}, headers=h)


def test_assistant_refuses_commands_and_returns_facts_without_model(client, monkeypatch):
    h = headers(client, 'pytest_admin')
    r = client.post('/api/agent/ask', json={'question': 'Move the robot to home'}, headers=h).json()
    assert r.get('refused') is True
    monkeypatch.setattr(agent, 'available_model', lambda: None)
    r = client.post('/api/agent/ask', json={'question': 'How many alarms today?'}, headers=h).json()
    assert r['model'] is None and 'robot' in r['facts']


def test_alarm_manual_api_and_permissions(client, monkeypatch):
    h, viewer = headers(client, 'pytest_admin'), headers(client, 'pytest_viewer')
    with pool.cursor() as cur:
        cur.execute('SELECT count(*) AS n FROM alarm_codes')
        if cur.fetchone()['n'] == 0:
            pytest.skip('alarm manual not imported (tools/import_alarm_manual.py)')
    assert client.get('/api/alarms/codes', headers=viewer).status_code == 403           # viewer has no audit.read
    found = client.get('/api/alarms/codes?q=srvo 50', headers=h).json()['codes']
    assert found[0]['code'] == 'SRVO-050'
    row = client.get('/api/alarms/codes/srvo-050', headers=h).json()
    assert row['code'] == 'SRVO-050' and row['actions'] and row['page'] and 'history' in row
    assert client.get('/api/alarms/codes/ABCD-999', headers=h).status_code == 404
    ref = client.get('/api/alarms/codes/SRVO-084', headers=h).json()                   # "see SRVO-062" borrows its steps
    assert ref['actions_from'] == 'SRVO-062' and ref['actions']
    monkeypatch.setattr(agent, 'available_model', lambda: None)
    r = client.post('/api/agent/ask', json={'question': 'what does SRVO-050 mean?'}, headers=h).json()
    assert r['intent'] == 'alarm_code' and 'SRVO-050' in r['answer'] and 'page' in r['answer']
    r = client.post('/api/agent/ask', json={'question': 'what is SRVO-999?'}, headers=h).json()
    assert 'SRVO-999 is not in the loaded alarm manual' in r['answer']


def test_audit_trail_records_sign_in_and_user_changes(client):
    assert login(client, 'nobody', 'wrong').status_code == 401
    h = headers(client, 'pytest_admin')
    client.post('/api/users', json={'username': 'pytest_audit', 'password': 'abcdefgh1', 'role': 'viewer'}, headers=h)
    rows = client.get('/api/audit?hours=1&kinds=app', headers=h).json()['rows']
    actions = {(r['action'], r['target']) for r in rows}
    assert ('sign_in', 'pytest_admin') in actions and ('sign_in_failed', 'nobody') in actions
    assert ('user_created', 'pytest_audit') in actions
    assert client.get('/api/audit', headers=headers(client, 'pytest_viewer')).status_code == 403
    with pytest.raises(Exception, match='append-only'):
        with pool.cursor() as cur:
            cur.execute("UPDATE audit_log SET actor = 'x' WHERE target = 'pytest_audit'")


def test_forecast_and_active_alarms(client):
    h, viewer = headers(client, 'pytest_admin'), headers(client, 'pytest_viewer')
    assert client.get('/api/mes/forecast?horizon=2weeks', headers=h).status_code == 422
    for horizon in ('30m', '1h', '3h', 'shift', 'day'):
        f = client.get(f'/api/mes/forecast?horizon={horizon}', headers=viewer).json()
        assert f['horizon'] == horizon and ('reason' in f if not f['ok'] else f['expected']['low'] <= f['expected']['mean'] <= f['expected']['high'])
        if f['ok']:
            means = [p['mean'] for p in f['forecast']]
            assert means == sorted(means) and f['forecast'][0]['mean'] == f['actual'][-1]['n']   # rises from "now"
    r = client.get('/api/alarms/active', headers=viewer)                 # everyone who sees Live sees the alarm card
    assert r.status_code == 200 and isinstance(r.json()['alarms'], list)


def test_active_alarm_stays_until_cleared(client):
    from app.pipeline.contract import Event
    h = headers(client, 'pytest_admin')
    client.post('/api/robot/connect', json={'ip': 'simulator', 'model': 'fanuc-m20id-25'}, headers=h)
    client.post('/api/robot/disconnect', headers=h)                       # a session without its own simulator faults
    with pool.cursor() as cur:
        cur.execute("INSERT INTO events (t, robot_id, source, type, code, message, data) VALUES "
                    "(now(), %s, 'simulated', 'alarm', 'SRVO-050', 'Collision Detect alarm (G:1 A:3)', '{}')", (SIM_ROBOT,))
    active = client.get('/api/alarms/active', headers=h).json()['alarms']
    a = next(x for x in active if x['code'] == 'SRVO-050')
    if a['in_manual']:
        assert a['cause'] and a['solution']
    with pool.cursor() as cur:
        cur.execute("INSERT INTO events (t, robot_id, source, type, code, message, data) VALUES "
                    "(now() + interval '1 ms', %s, 'simulated', 'alarm_clear', 'SRVO-050', 'reset', '{}')", (SIM_ROBOT,))
    assert all(x['code'] != 'SRVO-050' for x in client.get('/api/alarms/active', headers=h).json()['alarms'])
