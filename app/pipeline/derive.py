"""Source-independent derivations: joint/TCP speed and change events (I/O, status, program, mode, cycle).

Runs on every sample of every source, so a simulator and a real controller are treated identically.
"""
import math

from app.pipeline.contract import SIGNALS, Event

GAP_RESET_S = 0.5          # a gap longer than this restarts speed estimation (no fake spike after a dropout)
SPEED_FILTER = 0.35        # EMA weight of the newest finite-difference speed (0..1)
CYCLE_DONE_BIT = 18        # DO[103] CYCLE_DONE rising edge = end of a cycle (configurable per cell later)


class Deriver:
    def __init__(self):
        self.prev = None
        self.qd = None
        self.tcp_speed = None
        self.last_cycle_end = None
        self.cycle_no = 0

    def process(self, s):
        """Fill s.qd / s.tcp_speed; return the list of change events this sample causes."""
        events = []
        p = self.prev
        dt = (s.t - p.t) if p else 0.0
        if p is None or dt <= 0 or dt > GAP_RESET_S:
            self.qd = [0.0] * 6
            self.tcp_speed = 0.0
        else:
            raw = [(a - b) / dt for a, b in zip(s.q, p.q)]
            self.qd = [SPEED_FILTER * r + (1 - SPEED_FILTER) * o for r, o in zip(raw, self.qd)]
            if s.tcp and p.tcp:
                v = math.dist(s.tcp[:3], p.tcp[:3]) / dt
                self.tcp_speed = SPEED_FILTER * v + (1 - SPEED_FILTER) * self.tcp_speed
        s.qd = [round(v, 3) for v in self.qd]
        s.tcp_speed = round(self.tcp_speed, 2)

        if p is not None:
            changed = s.dio ^ p.dio
            for bit, name in SIGNALS.items():
                if changed >> bit & 1:
                    events.append(self._event(s, 'io_change', name, f"{name} {'ON' if s.dio >> bit & 1 else 'OFF'}",
                                              {'bit': bit, 'value': s.dio >> bit & 1}))
            for attr, kind in (('status', 'status_change'), ('program', 'program_change'), ('mode', 'mode_change')):
                old, new = getattr(p, attr), getattr(s, attr)
                if old != new:
                    events.append(self._event(s, kind, new, f'{attr}: {old} -> {new}', {'from': old, 'to': new}))
            if (s.dio >> CYCLE_DONE_BIT & 1) and not (p.dio >> CYCLE_DONE_BIT & 1):
                self.cycle_no += 1
                duration = None if self.last_cycle_end is None else round(s.t - self.last_cycle_end, 3)
                self.last_cycle_end = s.t
                events.append(self._event(s, 'cycle_end', s.program, f'cycle {self.cycle_no} done' +
                                          (f' in {duration:.2f} s' if duration else ''),
                                          {'cycle': self.cycle_no, 'duration_s': duration,
                                           'registers': dict(s.registers)}))
        self.prev = s
        return events

    @staticmethod
    def _event(s, kind, code, message, data):
        return Event(t=s.t, robot_id=s.robot_id, source=s.source, type=kind, code=code, message=message, data=data)
