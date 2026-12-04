"""The one data shape every source (simulator, live controller, ROBOGUIDE, replay) produces.

See docs/02_DATA_USAGE_APPROACH.md §2. Collectors fill the *raw* fields; the Deriver adds speeds; the hub, the
database writer and the UI only ever see these classes.
"""
from dataclasses import asdict, dataclass, field
from typing import Optional

SOURCES = ('live', 'roboguide', 'simulated', 'replay')
EVENT_TYPES = ('alarm', 'alarm_clear', 'cycle_start', 'cycle_end', 'io_change', 'program_change',
               'mode_change', 'status_change', 'backup', 'gateway')

# Monitored digital signals: bit index in Sample.dio -> name. Real mapping is set per cell on day 1.
SIGNALS = {
    0: 'UO[2] SYSRDY', 1: 'UO[3] PROGRUN', 2: 'UO[4] PAUSED', 3: 'UO[6] FAULT',
    8: 'DI[101] PART_PRESENT', 9: 'DI[102] GRIP_CLOSED', 10: 'DI[103] GRIP_OPEN', 11: 'DI[104] MACHINE_READY',
    16: 'DO[101] GRIP_CLOSE', 17: 'DO[102] GRIP_OPEN', 18: 'DO[103] CYCLE_DONE',
}


@dataclass
class Sample:
    t: float                      # gateway wall time, epoch seconds (UTC)
    robot_id: str
    source: str
    q: list                       # J1..J6 deg, controller terms
    tcp: Optional[list] = None    # X Y Z mm, W P R deg (FANUC world)
    override: Optional[int] = None
    mode: Optional[str] = None    # AUTO / T1 / T2
    status: Optional[str] = None  # running / paused / aborted / idle / alarm
    program: Optional[str] = None
    line: Optional[int] = None
    dio: int = 0
    registers: dict = field(default_factory=dict)   # e.g. {"R[1]": cycle count}; not stored per sample
    # derived (Deriver)
    qd: Optional[list] = None
    tcp_speed: Optional[float] = None

    def to_json(self):
        data = asdict(self)
        data['kind'] = 'sample'
        return data


@dataclass
class Event:
    t: float
    robot_id: str
    source: str
    type: str
    code: Optional[str] = None
    message: Optional[str] = None
    data: dict = field(default_factory=dict)

    def to_json(self):
        data = asdict(self)
        data['kind'] = 'event'
        return data
