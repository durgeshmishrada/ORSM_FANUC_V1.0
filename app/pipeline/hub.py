"""In-memory hub: ring buffer of recent data, rate/jitter statistics, and fan-out to browser clients.

The collector calls `publish_*` and never waits: each client has its own bounded queue; a slow client loses old
sample frames (newest wins) but never slows the collector or other clients.
"""
import asyncio
import collections
import statistics
import time

from app.pipeline.contract import Event

CLIENT_QUEUE = 300


class Client:
    def __init__(self):
        self.queue = asyncio.Queue(CLIENT_QUEUE)
        self.dropped = 0

    def offer(self, message, important=False):
        if self.queue.full():
            if not important:
                self.dropped += 1
                return
            try:  # make room for events: drop the oldest frame
                self.queue.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(message)


class Hub:
    def __init__(self, buffer_seconds, sample_hz, ui_hz):
        self.samples = collections.deque(maxlen=int(buffer_seconds * sample_hz * 1.2))
        self.events = collections.deque(maxlen=2000)
        self.clients = set()
        self.ui_period = 1.0 / ui_hz
        self.latest = None
        self._last_sent = 0.0
        self._intervals = collections.deque(maxlen=2000)
        self._last_t = None
        self.health = {}

    # --- producer side -------------------------------------------------------------------------------------------
    def publish_sample(self, s):
        if self._last_t is not None:
            self._intervals.append(s.t - self._last_t)
        self._last_t = s.t
        self.samples.append(s)
        self.latest = s
        now = time.monotonic()
        if now - self._last_sent >= self.ui_period * 0.95:
            self._last_sent = now
            message = s.to_json()
            for client in list(self.clients):
                client.offer(message)

    def publish_event(self, e: Event):
        self.events.append(e)
        message = e.to_json()
        for client in list(self.clients):
            client.offer(message, important=True)

    def publish_health(self, health):
        self.health = health
        message = {'kind': 'health', **health}
        for client in list(self.clients):
            client.offer(message, important=True)

    def publish_connection(self, state):
        message = {'kind': 'connection', **state}
        for client in list(self.clients):
            client.offer(message, important=True)

    def reset(self):
        """New robot connection: forget the previous robot's data (clients stay subscribed)."""
        self.samples.clear()
        self.events.clear()
        self.latest = None
        self._intervals.clear()
        self._last_t = None

    def rate_stats(self, window_s=1.0):
        """Achieved sample rate and jitter (std of intervals) over roughly the last `window_s` seconds."""
        intervals = list(self._intervals)
        total, recent = 0.0, []
        for dt in reversed(intervals):
            total += dt
            recent.append(dt)
            if total >= window_s:
                break
        if len(recent) < 2:
            return {'rate_hz': 0.0, 'jitter_ms': None}
        mean = sum(recent) / len(recent)
        return {'rate_hz': round(1.0 / mean, 2) if mean > 0 else 0.0,
                'jitter_ms': round(statistics.pstdev(recent) * 1000, 3)}

    # --- consumer side -------------------------------------------------------------------------------------------
    def subscribe(self):
        client = Client()
        self.clients.add(client)
        return client

    def unsubscribe(self, client):
        self.clients.discard(client)

    def recent_samples(self, seconds, max_points=600):
        if not self.samples:
            return []
        cutoff = self.samples[-1].t - seconds
        picked = [s for s in self.samples if s.t >= cutoff]
        step = max(1, len(picked) // max_points)
        return [s.to_json() for s in picked[::step]]
