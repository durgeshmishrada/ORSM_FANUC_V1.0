"""Live, READ-ONLY collector for a FANUC controller using channels that need no paid option: the built-in web server
(HTTP) and FTP on the MD: device. SNPX (fast) follows once day-1 shows it is installed.

!! Unverified against a real controller (written 2026-12-04, robot connects 2026-12-05). The diagnostic file formats
!! are parsed tolerantly; `last_raw` keeps the latest raw text so the parser can be fitted to the real files.
!! When a value can't be parsed it is reported as an error, never filled in.

Reads:
- position: /MD/CURPOS.DG (HTTP; FTP fallback) -> joints J1..J6 (deg) and, if present, world X Y Z W P R
- alarms:   /MD/ERRALL.LS every few seconds -> new alarm-code lines become `alarm` events
"""
import asyncio
import ftplib
import io
import re
import time
import urllib.error
import urllib.request

from app.pipeline.contract import Event, Sample
from app.robot import m20id25 as robot

PORTS = {80: 'http', 21: 'ftp', 18245: 'snpx', 23: 'telnet', 4840: 'opcua'}
NUMBER = r'(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)'
JOINT_RE = re.compile(r'\bJ\s*([1-6])\s*[:=]?\s*' + NUMBER)
CART_RE = re.compile(r'\b([XYZWPR])\s*[:=]\s*' + NUMBER)
ALARM_RE = re.compile(r'\b([A-Z]{3,4}-\d{3,4})\b\s*(.*)')   # SRVO-062, also 4-digit numbers


class ParseError(Exception):
    pass


def parse_curpos(text):
    """Joints (deg) and optional world pose from a CURPOS.DG-like text of group 1.

    Takes the first complete J1..J6 set after a line mentioning 'joint' (else the first complete set in the text),
    and the first complete X..R set after a line mentioning 'world' (else none).
    """
    def first_complete(pattern, keys, start_word):
        lines = text.splitlines()
        start = 0
        for i, line in enumerate(lines):
            if start_word in line.lower():
                start = i
                break
        found = {}
        for line in lines[start:]:
            for key, value in pattern.findall(line):
                found.setdefault(key, float(value))
            if all(k in found for k in keys):
                return [found[k] for k in keys]
        return None

    joints = first_complete(JOINT_RE, ['1', '2', '3', '4', '5', '6'], 'joint')
    if joints is None:
        raise ParseError('no complete J1..J6 set found in CURPOS.DG')
    cart = first_complete(CART_RE, ['X', 'Y', 'Z', 'W', 'P', 'R'], 'world') if 'world' in text.lower() else None
    return joints, cart


def parse_alarm_lines(text):
    """(code, message) for every line that carries a FANUC-style alarm code, in file order."""
    out = []
    for line in text.splitlines():
        match = ALARM_RE.search(line)
        if match:
            out.append((match.group(1), match.group(2).strip()[:200], line.strip()))
    return out


RESET_RE = re.compile(r'\bR\s?E\s?S\s?E\s?T\b')


def alarm_changes(text, seen, open_alarms):
    """New alarms and their clears from the alarm history text, compared with the lines seen before.
    [A] errall.ls lists the newest entry first (as the teach pendant history does), and an operator reset writes a
    RESET line; each line carries its own time stamp, so it is unique. To be confirmed with the real file on day 1.
    First read (seen is None): history only, nothing is new. open_alarms (set of codes) is updated in place."""
    if seen is None:
        return []
    changes = []
    for raw in reversed([l.strip() for l in text.splitlines() if l.strip()]):   # oldest new line first
        if raw in seen:
            continue
        match = ALARM_RE.search(raw)
        if match:
            changes.append(('alarm', match.group(1), match.group(2).strip()[:200], raw))
            open_alarms.add(match.group(1))
        elif RESET_RE.search(raw) and open_alarms:
            for code in sorted(open_alarms):
                changes.append(('alarm_clear', code, 'reset on the controller', raw))
            open_alarms.clear()
    return changes


async def discover(ip, timeout=1.5):
    """Which controller ports answer (TCP connect only)."""
    async def check(port):
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
            writer.close()
            return True
        except (OSError, asyncio.TimeoutError):
            return False
    results = await asyncio.gather(*(check(p) for p in PORTS))
    return {PORTS[p]: ok for p, ok in zip(PORTS, results)}


class FanucLiveCollector:
    source = 'live'

    def __init__(self, robot_id, ip, channels, poll_hz=5.0, ftp_user='anonymous', ftp_password=''):
        self.robot_id = robot_id
        self.ip = ip
        self.channels = channels
        self.period = 1.0 / poll_hz
        self.ftp_user, self.ftp_password = ftp_user, ftp_password
        self.missed = 0
        self.reads = 0
        self.last_error = None
        self.last_raw = {}
        self.position_channel = None
        self._seen_alarm_lines = None
        self._open_alarms = set()

    # --- blocking readers (run in a thread) ----------------------------------------------------------------------
    def _http(self, path):
        with urllib.request.urlopen(f'http://{self.ip}{path}', timeout=2.0) as response:
            return response.read(1_000_000).decode('latin-1')

    def _ftp(self, name):
        ftp = ftplib.FTP()
        ftp.connect(self.ip, 21, timeout=3.0)
        try:
            ftp.login(self.ftp_user, self.ftp_password)
            buffer = io.BytesIO()
            ftp.retrbinary(f'RETR md:{name}', buffer.write)
            return buffer.getvalue().decode('latin-1')
        finally:
            try:
                ftp.quit()
            except (OSError, ftplib.Error):
                ftp.close()

    def _read_file(self, name):
        errors = []
        if self.channels.get('http'):
            try:
                text = self._http(f'/MD/{name.upper()}')
                self.position_channel = 'http'
                return text
            except (OSError, urllib.error.URLError, ValueError) as error:
                errors.append(f'http: {error}')
        if self.channels.get('ftp'):
            try:
                text = self._ftp(name.lower())
                self.position_channel = 'ftp'
                return text
            except (OSError, ftplib.Error) as error:
                errors.append(f'ftp: {error}')
        raise ParseError(f'{name} not readable ({"; ".join(errors) or "no http/ftp channel open"})')

    # --- loop ----------------------------------------------------------------------------------------------------
    async def run(self, emit_sample, emit_event, stop):
        next_alarm_read = 0.0
        while not stop.is_set():
            t_start = time.monotonic()
            try:
                text = await asyncio.to_thread(self._read_file, 'curpos.dg')
                self.last_raw['curpos.dg'] = text[:4000]
                joints, cart = parse_curpos(text)
                tcp = cart if cart is not None else robot.forward(joints)[1]
                emit_sample(Sample(t=time.time(), robot_id=self.robot_id, source=self.source,
                                   q=[round(v, 4) for v in joints], tcp=[round(v, 3) for v in tcp]))
                self.reads += 1
                self.last_error = None
            except ParseError as error:
                self.last_error = str(error)
                self.missed += 1
            except Exception as error:  # noqa: BLE001 - a reader problem must not kill the gateway
                self.last_error = f'{type(error).__name__}: {error}'
                self.missed += 1

            if time.monotonic() >= next_alarm_read:
                next_alarm_read = time.monotonic() + 5.0
                await self._read_alarms(emit_event)

            delay = self.period - (time.monotonic() - t_start)
            await asyncio.sleep(max(delay, 0.05 if self.last_error else 0))

    async def _read_alarms(self, emit_event):
        try:
            text = await asyncio.to_thread(self._read_file, 'errall.ls')
        except Exception:  # noqa: BLE001 - alarm file is optional
            return
        self.last_raw['errall.ls'] = text[:4000]
        for kind, code, message, line in alarm_changes(text, self._seen_alarm_lines, self._open_alarms):
            emit_event(Event(t=time.time(), robot_id=self.robot_id, source=self.source, type=kind, code=code,
                             message=message, data={'raw': line}))
        self._seen_alarm_lines = {l.strip() for l in text.splitlines() if l.strip()}
