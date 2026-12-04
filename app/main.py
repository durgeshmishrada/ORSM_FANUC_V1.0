"""ORSM (OMINISIGHT Robotic System Monitoring): gateway + API + web UI in one process.

Run:  python -m app            (then open http://127.0.0.1:8090)
"""
import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import re
import threading
import time
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import agent, alarms, auth, mes
from app.users_api import router as users_router
from app.collectors.fanuc_live import FanucLiveCollector, discover
from app.collectors.simulator import Simulator
from app.config import ROOT, settings
from app.db import pool
from app.pipeline.contract import SIGNALS
from app.pipeline.derive import Deriver
from app.pipeline.hub import Hub
from app.pipeline.writer import Writer, health_row
from app.robot import m20id25 as robot

LOG = logging.getLogger('twin')
DIST = ROOT / 'frontend' / 'dist'
MODELS = {'fanuc-m20id-25': robot.MODEL}
HOSTNAME = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$')
NO_DATA_AFTER_S = 8.0


class Gateway:
    """Owns the robot connection (collector), the deriver, the hub and the writer."""

    def __init__(self):
        self.hub = Hub(settings.buffer_seconds, max(settings.sample_hz, settings.live_poll_hz), settings.ui_hz)
        self.writer = Writer(settings.db_dsn, settings.raw_retention_days)
        self.deriver = Deriver()
        self.collector = None
        self.collector_stop = asyncio.Event()
        self.collector_task = None
        self.stop = asyncio.Event()
        self.started = time.time()
        self.tasks = []
        self.robot_id = None
        self.connection = {'state': 'disconnected', 'model': None, 'model_name': None, 'ip': None, 'channels': {},
                           'since': None, 'error': None, 'source': None, 'by': None}
        self._last_state = None

    # --- data path -----------------------------------------------------------------------------------------------
    def on_sample(self, s):
        for e in self.deriver.process(s):
            self.on_event(e)
        self.hub.publish_sample(s)
        self.writer.put_sample(s)

    def on_event(self, e):
        self.hub.publish_event(e)
        self.writer.put_event(e)

    # --- connection ----------------------------------------------------------------------------------------------
    def public_state(self):
        c = dict(self.connection)
        c['robot_id'] = self.robot_id
        if self.collector is not None:
            c['reads'] = getattr(self.collector, 'reads', None)
            c['read_error'] = getattr(self.collector, 'last_error', None)
            c['position_channel'] = getattr(self.collector, 'position_channel', None)
        latest = self.hub.latest
        c['last_sample_age_s'] = round(time.time() - latest.t, 1) if latest else None
        return c

    def _set(self, **changes):
        self.connection.update(changes)
        self._broadcast_state()

    def _broadcast_state(self):
        self.hub.publish_connection(self.public_state())

    async def connect(self, ip, model, username):
        await self.disconnect(username, log=False)
        self.robot_id = f'{model}@{ip}'
        self.deriver = Deriver()
        self.hub.reset()
        self._set(state='connecting', model=model, model_name=MODELS[model], ip=ip, channels={}, since=time.time(),
                  error=None, by=username, source=None)
        self._log(username, 'connect', {})
        if ip == 'simulator':
            self.collector = Simulator(self.robot_id, settings.sample_hz, fault_rate=0.08)
            self._set(source='simulated', channels={'simulator': True})
        else:
            channels = await discover(ip)
            self._set(channels=channels)
            if not (channels.get('http') or channels.get('ftp')):
                message = ('No readable channel: neither the web server (HTTP 80) nor FTP (21) answers at '
                           f'{ip}. Check the IP, the cable/subnet, and that HTTP/FTP are enabled on the controller.')
                self._set(state='failed', error=message)
                self._log(username, 'failed', {'channels': channels, 'error': message})
                return self.public_state()
            self.collector = FanucLiveCollector(self.robot_id, ip, channels, settings.live_poll_hz,
                                                settings.ftp_user, settings.ftp_password)
            self._set(source='live')
        self.writer.put_robot(self.robot_id, MODELS[model], f'{MODELS[model]} @ {ip}', ip)
        self.collector_stop = asyncio.Event()
        self.collector_task = asyncio.create_task(self.collector.run(self.on_sample, self.on_event, self.collector_stop))
        return self.public_state()

    async def disconnect(self, username, log=True):
        if self.collector_task is not None:
            self.collector_stop.set()
            self.collector_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.collector_task
        had = self.connection['state'] != 'disconnected'
        self.collector, self.collector_task = None, None
        if log and had:
            self._log(username, 'disconnect', {})
        self._set(state='disconnected', since=time.time(), error=None)
        return self.public_state()

    def _log(self, username, action, detail):
        c = self.connection
        async def write():
            def run():
                with pool.cursor() as cur:
                    cur.execute('INSERT INTO robot_connections (username, robot_id, model, controller, action, detail) '
                                'VALUES (%s, %s, %s, %s, %s, %s::jsonb)',
                                (username, self.robot_id or '-', c['model'] or '-', c['ip'] or '-', action,
                                 json.dumps(detail, default=str)))
            with contextlib.suppress(Exception):
                await asyncio.to_thread(run)
        asyncio.get_running_loop().create_task(write())

    # --- background ----------------------------------------------------------------------------------------------
    async def start(self):
        self.writer.start()
        with contextlib.suppress(pool.DatabaseUnavailable):
            await asyncio.to_thread(pool.init)
        self.tasks = [asyncio.create_task(self._health_loop(), name='health')]

    async def _health_loop(self):
        while not self.stop.is_set():
            await asyncio.sleep(1.0)
            # connection state from data flow: receiving / no data
            c = self.connection
            latest = self.hub.latest
            if c['state'] in ('connecting', 'receiving', 'no_data'):
                fresh = latest is not None and time.time() - latest.t < max(3.0, 3.0 / settings.live_poll_hz)
                if fresh:
                    new = 'receiving'
                elif time.time() - (c['since'] or 0) > NO_DATA_AFTER_S:
                    new = 'no_data'
                else:
                    new = c['state']
                if new != c['state']:
                    if new == 'receiving':
                        self._log(c['by'], 'connected', {'channels': c['channels']})
                    self.connection['state'] = new
            stats = self.hub.rate_stats()
            stats['missed'] = getattr(self.collector, 'missed', 0)
            backlog = self.writer.backlog()
            w = self.writer.stats
            self.hub.publish_health({'t': time.time(), 'source': c['source'], **stats, 'clients': len(self.hub.clients),
                                     'connection': self.public_state(),
                                     'db': {'connected': w['connected'], 'backlog': backlog, 'dropped': w['dropped'],
                                            'written_samples': w['written_samples'], 'last_error': w['last_error'],
                                            'last_flush_ms': w['last_flush_ms']}})
            if self.robot_id and self.collector is not None:
                self.writer.put_health(health_row(self.robot_id, c['source'] or 'live', 'position', stats, backlog,
                                                  w['dropped']))

    async def close(self):
        self.stop.set()
        await self.disconnect(None, log=False)
        for task in self.tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await asyncio.to_thread(self.writer.stop)
        pool.close()


gateway: Gateway | None = None


@contextlib.asynccontextmanager
async def lifespan(_app):
    global gateway
    gateway = Gateway()
    await gateway.start()
    if os.environ.get('TWIN_AI_WARMUP', '1') == '1':
        threading.Thread(target=agent.warm_up, daemon=True, name='ai-warmup').start()   # first answer without model load
    yield
    await gateway.close()


app = FastAPI(title='ORSM · OMINISIGHT Robotic System Monitoring', lifespan=lifespan, docs_url='/api/docs', openapi_url='/api/openapi.json')
app.include_router(users_router)


@app.exception_handler(pool.DatabaseUnavailable)
async def db_unavailable(_request, error):
    return JSONResponse({'detail': f'Database not reachable: {error}'}, status_code=503)


# --- auth ------------------------------------------------------------------------------------------------------------
@app.post('/api/auth/token')
async def token(request: Request):
    form = parse_qs((await request.body()).decode())
    username = (form.get('username') or [''])[0].strip()
    password = (form.get('password') or [''])[0]
    row = await asyncio.to_thread(auth.authenticate, username, password)
    client = request.client.host if request.client else None
    if not row:
        await asyncio.to_thread(alarms.audit, username[:60] or None, 'sign_in_failed', username[:60], {'from': client})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Sign-in failed. Check your username and password.')
    await asyncio.to_thread(alarms.audit, row['username'], 'sign_in', row['username'], {'from': client})
    return {'access_token': auth.make_token(row['username'], row['role']), 'token_type': 'bearer'}


@app.get('/api/auth/me')
def me(user=Depends(auth.current_user)):
    return auth.public_user(user)


# --- robot -----------------------------------------------------------------------------------------------------------
class ConnectRequest(BaseModel):
    ip: str
    model: str


def robot_info():
    return {'model': robot.MODEL, 'axes': robot.AXES, 'limits': robot.LIMITS.tolist(),
            'drawn_j3_limits': robot.DRAWN_J3_LIMITS, 'max_speed': robot.MAX_SPEED.tolist(),
            'payload_kg': robot.PAYLOAD_KG, 'reach_mm': robot.REACH_MM, 'origins': robot.ORIGINS.tolist(),
            'axis_vectors': robot.AXIS_VECTORS.tolist(), 'flange': robot.FLANGE.tolist(), 'world_z': robot.WORLD_Z,
            'signals': {str(k): v for k, v in SIGNALS.items()}, 'ui_hz': settings.ui_hz}


@app.get('/api/robot/models')
def robot_models(_user=Depends(auth.require('live.read'))):
    return [{'id': k, 'name': v} for k, v in MODELS.items()]


@app.get('/api/robot/info')
def api_robot_info(_user=Depends(auth.require('live.read'))):
    return robot_info()


@app.get('/api/robot/connection')
def connection(_user=Depends(auth.require('live.read'))):
    state = gateway.public_state()
    state['simulator_available'] = settings.allow_simulator
    try:
        with pool.cursor() as cur:
            cur.execute("SELECT controller, model FROM robot_connections WHERE action IN ('connect', 'connected') "
                        "AND controller <> 'simulator' ORDER BY t DESC LIMIT 1")
            last = cur.fetchone()
        state['last_used'] = dict(last) if last else None
    except pool.DatabaseUnavailable:
        state['last_used'] = None
    return state


@app.post('/api/robot/connect')
async def connect(body: ConnectRequest, user=Depends(auth.require('robot.connect'))):
    ip = body.ip.strip()
    if body.model not in MODELS:
        raise HTTPException(422, f'Unsupported model {body.model!r}. Supported: {", ".join(MODELS.values())}.')
    if ip == 'simulator':
        if not settings.allow_simulator:
            raise HTTPException(422, 'The simulator is switched off. Enter the robot controller IP address.')
    else:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            if not HOSTNAME.match(ip):
                raise HTTPException(422, 'Enter a valid IP address (e.g. 192.168.1.10) or host name.') from None
    return await gateway.connect(ip, body.model, user['username'])


@app.post('/api/robot/disconnect')
async def disconnect(user=Depends(auth.require('robot.connect'))):
    return await gateway.disconnect(user['username'])


@app.get('/api/robot/raw')
def raw(_user=Depends(auth.require('users.manage'))):
    """Latest raw controller files (admin; used to fit the parsers to the real controller)."""
    return {'raw': getattr(gateway.collector, 'last_raw', {}), 'state': gateway.public_state()}


# --- MES and assistant -----------------------------------------------------------------------------------------------
@app.get('/api/mes/summary')
def mes_summary(hours: float = 8.0, _user=Depends(auth.require('mes.read'))):
    robot_id = gateway.robot_id
    if robot_id is None:
        with pool.cursor() as cur:
            cur.execute('SELECT robot_id FROM samples_1s ORDER BY t DESC LIMIT 1')
            row = cur.fetchone()
        robot_id = row['robot_id'] if row else None
    if robot_id is None:
        return {'robot_id': None, 'empty': True, 'hours': hours}
    return mes.summary(robot_id, hours)


@app.get('/api/mes/forecast')
def mes_forecast(horizon: str = '1h', _user=Depends(auth.require('mes.read'))):
    if horizon not in mes.HORIZONS:
        raise HTTPException(422, f"horizon must be one of {', '.join(mes.HORIZONS)}")
    robot_id = gateway.robot_id
    if robot_id is None:
        with pool.cursor() as cur:
            cur.execute('SELECT robot_id FROM samples_1s ORDER BY t DESC LIMIT 1')
            row = cur.fetchone()
        robot_id = row['robot_id'] if row else None
    if robot_id is None:
        return {'ok': False, 'horizon': horizon, 'reason': 'No robot data recorded yet.'}
    return mes.forecast(robot_id, horizon)


@app.get('/api/alarms/active')
def alarms_active(_user=Depends(auth.require('live.read'))):
    return alarms.active()


class AskRequest(BaseModel):
    question: str = Field(max_length=1000)
    hours: float = Field(8.0, gt=0, le=168)
    history: list[dict] = Field(default_factory=list, max_length=10)   # earlier turns [{q, a}] for follow-up questions


@app.post('/api/agent/ask')
async def agent_ask(body: AskRequest, _user=Depends(auth.require('ai.ask'))):
    return await asyncio.to_thread(agent.ask, gateway, body.question, body.hours, body.history)


# --- alarms and audit --------------------------------------------------------------------------------------------
@app.get('/api/alarms/recorded')
def alarms_recorded(hours: float = 24, code: str | None = None, _user=Depends(auth.require('audit.read'))):
    return alarms.recorded(hours, code=code)


@app.get('/api/alarms/codes')
def alarm_codes(q: str = '', _user=Depends(auth.require('audit.read'))):
    return {'codes': alarms.search(q)}


@app.get('/api/alarms/codes/{code}')
def alarm_code(code: str, _user=Depends(auth.require('audit.read'))):
    row = alarms.get_code(code)
    if not row:
        raise HTTPException(404, f'{code} is not in the alarm manual.')
    return {**row, 'history': alarms.recorded(24 * 30, code=row['code'])['top']}


@app.post('/api/alarms/codes/{code}/simplify')
async def alarm_simplify(code: str, force: bool = False, user=Depends(auth.require('audit.read'))):
    if force and 'alarms.edit' not in auth.ROLE_PERMISSIONS.get(user['role'], set()):
        raise HTTPException(403, 'Only an admin can rewrite the plain-language version.')
    text, info = await asyncio.to_thread(alarms.simplify, code, force)
    if text is None:
        raise HTTPException(404 if info == 'code not in the manual' else 503, info)
    return {'code': alarms.normalise(code), 'simple_text': text, 'model': info}


class AlarmCodeChange(BaseModel):
    title: str | None = Field(None, max_length=200)
    explanation: str | None = Field(None, max_length=5000)
    actions: list[str] | None = Field(None, max_length=30)
    notes: list[str] | None = Field(None, max_length=20)


@app.patch('/api/alarms/codes/{code}')
def alarm_code_change(code: str, body: AlarmCodeChange, user=Depends(auth.require('alarms.edit'))):
    if not alarms.get_code(code):
        raise HTTPException(404, f'{code} is not in the alarm manual.')
    return alarms.update_code(code, body.model_dump(exclude_none=True), user['username'])


@app.get('/api/audit')
def audit_trail(hours: float = 24, kinds: str = 'app,connection,alarm,robot', q: str = '',
                _user=Depends(auth.require('audit.read'))):
    return {'hours': hours, 'rows': alarms.trail(hours, kinds.split(','), q)}


@app.get('/api/agent/status')
async def agent_status(_user=Depends(auth.require('ai.ask'))):
    return {'model': await asyncio.to_thread(agent.available_model)}


@app.get('/api/status')
def api_status():
    return {'uptime_s': round(time.time() - gateway.started, 1), 'rate': gateway.hub.rate_stats(),
            'clients': len(gateway.hub.clients), 'connection': gateway.public_state(),
            'db': {**gateway.writer.stats, 'backlog': gateway.writer.backlog()}}


# --- live stream -----------------------------------------------------------------------------------------------------
@app.websocket('/ws/live')
async def ws_live(ws: WebSocket):
    try:
        user = await asyncio.to_thread(auth.user_from_token, ws.query_params.get('token', ''))
    except pool.DatabaseUnavailable:
        user = None
    if not user or 'live.read' not in auth.ROLE_PERMISSIONS.get(user['role'], set()):
        await ws.close(code=4401)
        return
    await ws.accept()
    client = gateway.hub.subscribe()
    try:
        await ws.send_json({'kind': 'hello', 'robot': robot_info(), 'connection': gateway.public_state(),
                            'recent_samples': gateway.hub.recent_samples(60),
                            'recent_events': [e.to_json() for e in list(gateway.hub.events)[-200:]],
                            'health': gateway.hub.health})
        while True:
            await ws.send_json(await client.queue.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        gateway.hub.unsubscribe(client)


# --- web app (built React front end) ---------------------------------------------------------------------------------
@app.get('/{path:path}')
def spa(path: str):
    if path.startswith('api/'):
        raise HTTPException(404)
    target = (DIST / path).resolve()
    if path and target.is_file() and DIST.resolve() in target.parents:
        return FileResponse(target)
    index = DIST / 'index.html'
    if not index.exists():
        return JSONResponse({'detail': 'Front end not built: cd frontend && npm install && npm run build'}, status_code=503)
    return FileResponse(index)

