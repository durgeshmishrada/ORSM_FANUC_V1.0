# 02 · How we use the data: approach per function

Status: draft for review, 2026-12-04. Builds on [01_FANUC_DATA_INVENTORY.md](01_FANUC_DATA_INVENTORY.md).
Goal: one small demo application that shows a customer, on one FANUC M-20iD/25, **a live digital twin, MES functions and an
agentic AI** together. It must also work as a prototype we can grow into the product.

Ground rules (same as MES_SYSTEM): read-only towards the robot · no data leaves the plant, works offline · simulated or
replayed data is always labelled and never shown as live · safety stays in the controller.

---

## 1. Architecture

```
            ┌──────────────── Gateway (Python, on a PC next to the robot) ────────────────┐
Controller ─┤ Collectors: SNPX fast poller · HTTP/CGTP poller · FTP file reader           │
 (or        │            · [demo only] Stream Motion · Simulator / Replay (same output)   │
 ROBOGUIDE, │ Normaliser → one sample/event contract, timestamped at the gateway          │
 or sim)    │ Fan-out:  ring buffer (last 10 min, RAM) · WebSocket hub · DB writer        │
            └────────────────────────────────────────────────────────────────────────────┘
                     │ WebSocket (live, 30–60 Hz to UI)        │ inserts (batched)
                     ▼                                          ▼
              Browser UI (three.js twin,                 Database: time-series + events
              charts, MES pages, AI chat)                + program backups (files)
                     ▲                                          │
                     └──────────── REST API ◄── Analytics jobs (cycle, health, prediction)
                                         ▲
                                   AI agent (read-only tools over API/DB)
```

Why this split:
- **Collectors are swappable.** Real robot, ROBOGUIDE, simulator and recorded replay all produce the same contract, so the
  UI, database and AI never care where data came from (only the `source` label changes).
- **The UI never gets the raw rate.** The DB keeps full rate; the WebSocket sends what the screen needs (decimated, with
  the latest value always included).

## 2. Data contract (one shape for everything)

Two message kinds, JSON over WebSocket, same fields in the database:

| Kind | Example | Rate |
|---|---|---|
| `sample` | `{t, source, robot, q[6], tcp[6], v_joint[6], v_tcp, override, mode, prog, line}` | fast channel rate |
| `event` | `{t, source, robot, type: alarm / alarm_clear / cycle_start / cycle_end / io_change / program_change / mode_change / backup, data}` | on change |

`source` ∈ `live`, `roboguide`, `simulated`, `replay`. The UI shows it as a badge on every page. Timestamps are taken at
the gateway with a monotonic clock plus wall time; achieved rate, jitter and missed polls are themselves published as
`gateway_health` samples.

## 3. High-frequency gathering (phase 1 core)

| Step | Approach |
|---|---|
| Fast loop | One SNPX connection; **one batched read per cycle** of a mapped block (joints, TCP, override, UO, key DI/DO, R[] counters). Target 100 Hz, accept what the controller gives, measure it. |
| Slow loop | HTTP/CGTP every 0.5–1 s: program status, active alarms, registers with comments. |
| Files | FTP every few minutes and on alarm: alarm history, `summary.dg`; daily: program/settings backup. |
| Derivations | Joint and TCP speed, acceleration from positions (filtered); cycle boundaries from UO/registers/program line. |
| Back-pressure | Collector never blocks on the UI or DB: ring buffer in RAM, DB writes batched every 0.5 s, WebSocket drops to newest frame if a client is slow. |
| Storage sizing | 6 joints + 6 TCP + 8 status fields ≈ 80 B/sample · 100 Hz ≈ 0.7 GB/day raw [A]. Keep raw 7–30 days, 1 s aggregates for 1–2 years, events forever. |
| Demo high-speed mode | Stream Motion at 4–8 ms with motor currents, only on our own robot running a PC-driven showcase motion (see 01, §2). |

## 4. Function by function

### 4.1 Live digital twin and motion display
- 3D M-20iD/25 (FANUC's official meshes, already in `Fanuc_steps/backup/fanuc-m20id-25/`) driven by live joints;
  interpolated between samples for smooth 60 fps.
- Overlays: TCP path trail (last N s), joint-limit margins (colour per joint), speed gauges per joint and TCP,
  override, mode, program/line, I/O lamps.
- **Ghost robot**: the nominal (golden) cycle drawn transparently next to the live robot, so deviation is visible.

### 4.2 History and replay
- Timeline scrubber over any time range: the twin replays from stored samples, with alarms and I/O on the timeline.
- "Jump to alarm": open the 30 s before and after any alarm, with path and speeds.
- Export of a time range (CSV / Parquet) for engineers.

### 4.3 Backups
| What | How | Frequency |
|---|---|---|
| Robot programs and settings (`*.tp`, `*.ls`, `*.sv`, `*.va`) | FTP read from the controller, stored versioned with hash | daily + on demand + on program change |
| Change detection | Diff of program text between backups → "program X changed, lines …" event | each backup |
| Our own data (time series, events) | DB dump to local disk / NAS, retention as in §3 | nightly |
| Restore | **Manual only**, by the robot owner using FANUC tools. We never write to the controller. | — |

### 4.4 Performance (MES side)
- **Cycle time** per cycle, per program; distribution, trend, best/median/worst; split into motion vs wait (robot idle on a
  DI/handshake) → shows where the cell waits (machine, operator, part supply).
- **Utilisation / availability**: time in AUTO running vs paused vs alarm vs servo off vs T1/T2 (teaching).
- **Counts**: cycles, parts (from registers or a part-done DO), NG count if the cell signals it.
- **OEE-style view** for one robot: availability × performance (vs ideal cycle time) × quality (if quality signal exists).
  Same definitions as MES_SYSTEM `kpi/` so numbers agree later.
- **Downtime list** with reasons: from alarms (auto reason) + operator-entered reason for longer stops.
- Shift report (PDF) and handover note.

### 4.5 Health monitoring
| Indicator | From | Honest limit |
|---|---|---|
| Joint travel, reversals, distance per axis per shift (wear load) | positions | solid |
| Peak / RMS speed and acceleration per axis per cycle | positions | solid |
| Cycle-to-cycle path deviation vs golden cycle (mm at TCP) | TCP pose | solid for repeated programs |
| Motor current / disturbance torque per axis per cycle | Stream Motion (demo) or a confirmed system variable | only if 01 §4.6 is confirmed |
| Alarm frequency, collision trips, servo-off events | alarms | solid |
| Hours: power-on, servo-on, running | system variables / our own counting | our counting is solid; controller hours to confirm |
| Reducer / grease state | FANUC ZDT (if licensed) | we show FANUC's verdict, we don't recompute it |

Health score per axis = weighted, explained indicators (every score links to the numbers behind it).

### 4.6 Predictive functions
Stated plainly to customers: **without failure history we predict trends and anomalies, not exact remaining life.**
- **Drift detection**: per program, per axis, compare each cycle's signature (cycle time, path deviation, peak speeds,
  current if available) with a baseline learned in the first N good cycles; alert on sustained drift (e.g. CUSUM / EWMA).
- **Anomaly detection**: unusual cycle vs the last 7 days (z-score first; isolation forest later).
- **Usage-based maintenance**: travel and hours against FANUC's maintenance intervals (grease, battery, cables) → "due in X
  days at current use". Intervals from the M-20iD/25 maintenance manual [to obtain].
- **Alarm precursors**: patterns that preceded past alarms (e.g. rising cycle time before a gripper fault).
- Demo: a replay of a recorded or simulated degradation clearly marked as SIMULATED.

### 4.7 Agentic AI assistant
- Same principles as MES_SYSTEM's assistant: **offline model, read-only, answers built from data with evidence links**.
- Tools the agent may call (read-only): `current_state`, `query_timeseries(range, signals)`, `list_alarms(range)`,
  `cycle_stats(range, program)`, `health(axis)`, `compare_cycles(a, b)`, `backup_diff(date1, date2)`,
  `alarm_manual(code)` (local FANUC alarm-code table).
- Example questions: "Why did the robot stop at 10:42?", "Is J2 working harder this week?", "Which program changed
  yesterday?", "What is today's cycle-time loss and where?", "Show me the last collision."
- Answer = short text + the numbers + a link that opens the twin replay or chart at that moment.

### 4.8 UI (one app, few pages)
Live (twin + gauges + state) · History (timeline replay) · Performance (cycle, OEE, downtime) · Health (axes, trends,
alerts) · Backups (versions, diffs) · Assistant (chat beside the twin) · Gateway (connection, achieved rates, source badge).

## 5. Simulation and replay (so the demo always works)
- **Simulator** collector: runs an M-20iD/25 pick-and-place program with the real kinematics and datasheet joint speeds,
  produces the same contract, can inject faults (gripper timeout, collision alarm, slow-down, drift).
- **Recorder / replay**: any live session can be recorded and replayed later at customer sites without a robot,
  labelled REPLAY.

## 6. Proposed phases (for discussion; detailed plan after your review)
| Phase | Delivers | Proven by |
|---|---|---|
| **1. Data** | Gateway with SNPX/HTTP/FTP collectors + simulator + replay, data contract, DB, live 3D twin with speeds, rate measurements | Achieved Hz / jitter report on ROBOGUIDE (and real robot if available); twin matches TP joint values |
| **2. Use** | History/replay, backups with diff, performance (cycle, utilisation, downtime), health indicators, drift/anomaly detection | Numbers checked against hand counts and TP screens; injected faults detected in simulator |
| **3. Show** | Assistant with read-only tools, polished UI pages, demo script and packaging (one installer / Docker) | Scripted customer demo run end-to-end, offline |

## 7. Decision needed: standalone or part of MES_SYSTEM?
| Option | For | Against |
|---|---|---|
| **A. Small standalone app** here (Python gateway + FastAPI + SQLite/DuckDB or TimescaleDB, React or plain three.js UI) | Fast to build, easy to carry to customers, one robot | Second codebase; must align contracts later |
| **B. Build inside MES_SYSTEM** (new FANUC collector feeding its MQTT → ingestion → TimescaleDB, new twin page, extend its assistant) | One product, reuses OEE, handover, AI, roles | Heavier to demo (Docker stack), MES rules and branch discipline apply |
| **C. Standalone now, MES contract from day one** (recommended) | Demo speed of A, the gateway publishes the MES event contract so it plugs into MES_SYSTEM later | Small extra effort to mirror the MES contract |
