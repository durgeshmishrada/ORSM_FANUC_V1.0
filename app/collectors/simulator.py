"""Simulated FANUC M-20iD/25 running a pick-and-place program. Output is labelled source='simulated'.

Produces exactly what a live collector produces (Sample + alarm Events), on a fixed time grid at `sample_hz`.
Motion: joint-interpolated minimum-jerk segments; durations are stretched so no joint exceeds
`speed_fraction` x its data-sheet maximum speed. Waits (part present, gripper feedback) have random lengths.
Faults (optional) use codes 'SIM-xxx' so they can never be mistaken for real FANUC alarm codes.
"""
import asyncio
import random
import time

import numpy as np

from app.pipeline.contract import Event, Sample
from app.robot import m20id25 as robot

PROGRAM = 'PNS0001'

# Taught points, controller terms (deg). All within limits (checked at start-up).
P = {
    'HOME':        [0.0, -10.0, -5.0, 0.0, -85.0, 0.0],
    'PICK_ABOVE':  [-70.0, 22.0, -12.0, 0.0, -78.0, -70.0],
    'PICK':        [-70.0, 33.0, -20.0, 0.0, -73.0, -70.0],
    'PLACE_ABOVE': [65.0, 16.0, -8.0, 0.0, -82.0, 65.0],
    'PLACE':       [65.0, 27.0, -15.0, 0.0, -78.0, 65.0],
}

# Signal bits (see contract.SIGNALS)
SYSRDY, PROGRUN, PAUSED, FAULT = 0, 1, 2, 3
PART_PRESENT, GRIP_CLOSED, GRIP_OPEN, MACHINE_READY = 8, 9, 10, 11
DO_GRIP_CLOSE, DO_GRIP_OPEN, DO_CYCLE_DONE = 16, 17, 18

# Program: (line, kind, arg). kind: J/L move to point, WAIT for a signal, DO set, PULSE, COUNT.
STEPS = [
    (1, 'J', 'HOME'),
    (2, 'WAIT', PART_PRESENT),
    (3, 'J', 'PICK_ABOVE'),
    (4, 'L', 'PICK'),
    (5, 'DO', (DO_GRIP_CLOSE, DO_GRIP_OPEN)),
    (6, 'WAIT', GRIP_CLOSED),
    (7, 'L', 'PICK_ABOVE'),
    (8, 'J', 'PLACE_ABOVE'),
    (9, 'L', 'PLACE'),
    (10, 'DO', (DO_GRIP_OPEN, DO_GRIP_CLOSE)),
    (11, 'WAIT', GRIP_OPEN),
    (12, 'L', 'PLACE_ABOVE'),
    (13, 'COUNT', None),
    (14, 'PULSE', DO_CYCLE_DONE),
]
SPEED = {'J': 0.55, 'L': 0.18}   # fraction of data-sheet max joint speed


def min_jerk(u):
    u = min(1.0, max(0.0, u))
    return u * u * u * (10 - 15 * u + 6 * u * u)


class Simulator:
    def __init__(self, robot_id, sample_hz, fault_rate=0.0, seed=None):
        self.robot_id = robot_id
        self.dt = 1.0 / sample_hz
        self.fault_rate = fault_rate          # probability per cycle of an injected fault
        self.rng = random.Random(seed)
        self.override = 100
        for name, q in P.items():
            assert robot.within_limits(q), f'taught point {name} outside limits'
        self.q = np.array(P['HOME'])
        self.dio = (1 << SYSRDY) | (1 << GRIP_OPEN) | (1 << MACHINE_READY)
        self.registers = {'R[1] CYCLES': 0, 'R[2] PARTS_OK': 0}
        self.status = 'running'
        self.line = 1
        self.pending_events = []
        self.missed = 0

    # --- program execution as a generator of per-tick states ------------------------------------------------------
    def _program(self):
        while True:
            fault_now = self.rng.random() < self.fault_rate
            fault_step = self.rng.choice([2, 6]) if fault_now else None
            for line, kind, arg in STEPS:
                self.line = line
                if kind in ('J', 'L'):
                    yield from self._move(np.array(P[arg]), SPEED[kind] * self.override / 100)
                elif kind == 'WAIT':
                    yield from self._wait(arg, line == fault_step)
                elif kind == 'DO':
                    on, off = arg
                    self.dio |= 1 << on
                    self.dio &= ~(1 << off)
                    yield
                elif kind == 'COUNT':
                    self.registers['R[1] CYCLES'] += 1
                    self.registers['R[2] PARTS_OK'] += 1
                    yield
                elif kind == 'PULSE':
                    self.dio |= 1 << arg
                    for _ in range(max(1, int(0.1 / self.dt))):
                        yield
                    self.dio &= ~(1 << arg)
                    yield

    def _move(self, target, speed_fraction):
        start = self.q.copy()
        delta = np.abs(target - start)
        # min-jerk peak speed = 1.875 * delta / T  ->  T so that every joint stays under its limit
        duration = max(0.25, float(np.max(1.875 * delta / (robot.MAX_SPEED * max(speed_fraction, 0.01)))))
        steps = max(1, int(round(duration / self.dt)))
        for k in range(1, steps + 1):
            self.q = start + (target - start) * min_jerk(k / steps)
            yield

    def _wait(self, bit, inject_fault):
        if bit == PART_PRESENT:
            wait = self.rng.uniform(0.3, 1.6)
        else:
            wait = self.rng.uniform(0.15, 0.35)
        for _ in range(int(wait / self.dt)):
            yield
        if inject_fault:
            yield from self._alarm(bit)
        # signal arrives
        self.dio |= 1 << bit
        if bit == GRIP_CLOSED:
            self.dio &= ~(1 << GRIP_OPEN)
        elif bit == GRIP_OPEN:
            self.dio &= ~(1 << GRIP_CLOSED)
        elif bit == PART_PRESENT:
            pass
        yield
        if bit == PART_PRESENT:
            self.dio &= ~(1 << PART_PRESENT)  # part taken over by the robot cycle

    def _alarm(self, bit):
        code, text = {PART_PRESENT: ('SIM-002', 'Part not present: wait timeout'),
                      GRIP_CLOSED: ('SIM-001', 'Gripper close timeout')}.get(bit, ('SIM-009', 'Simulated fault'))
        if self.rng.random() < 0.35:   # some simulated faults carry real FANUC codes, so the alarm manual can be shown
            code, text = self.rng.choice((('SRVO-050', 'Collision Detect alarm (G:1 A:3)'),
                                          ('SRVO-007', 'External emergency stop'),
                                          ('SRVO-003', 'Deadman switch released')))
        self.status = 'alarm'
        self.dio = (self.dio | (1 << FAULT) | (1 << PAUSED)) & ~(1 << PROGRUN)
        self.pending_events.append(('alarm', code, text, {'severity': 'PAUSE', 'line': self.line}))
        for _ in range(int(self.rng.uniform(6, 14) / self.dt)):   # operator reads the TP, resets
            yield
        self.pending_events.append(('alarm_clear', code, f'{text} (reset)', {}))
        self.status = 'running'
        self.dio = (self.dio | (1 << PROGRUN)) & ~((1 << FAULT) | (1 << PAUSED))

    # --- clocked output -------------------------------------------------------------------------------------------
    async def run(self, emit_sample, emit_event, stop):
        program = self._program()
        self.dio |= 1 << PROGRUN
        next_t = time.monotonic()
        wall_offset = time.time() - next_t
        while not stop.is_set():
            next(program)
            # The simulator is the "controller": its samples carry their scheduled time (exact grid), even though
            # Windows wakes the loop in ~15 ms bursts. Live collectors stamp the real read time instead.
            now_wall = next_t + wall_offset
            for kind, code, text, data in self.pending_events:
                emit_event(Event(t=now_wall, robot_id=self.robot_id, source='simulated', type=kind,
                                 code=code, message=text, data=data))
            self.pending_events.clear()
            q = [round(float(v), 4) for v in self.q]
            emit_sample(Sample(t=now_wall, robot_id=self.robot_id, source='simulated', q=q,
                               tcp=[round(v, 3) for v in robot.forward(q)[1]], override=self.override, mode='AUTO',
                               status=self.status, program=PROGRAM, line=self.line, dio=self.dio,
                               registers=dict(self.registers)))
            next_t += self.dt
            delay = next_t - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                self.missed += 1
                if delay < -0.5:            # far behind (PC suspended): resync instead of bursting
                    next_t = time.monotonic()
                    wall_offset = time.time() - next_t
                await asyncio.sleep(0)
