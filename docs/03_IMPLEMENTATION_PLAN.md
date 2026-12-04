# 03 · Implementation plan, phase by phase

Status: draft, 2026-12-04. Inputs: [01](01_FANUC_DATA_INVENTORY.md) (data), [02](02_DATA_USAGE_APPROACH.md) (approach).

## Decisions (from review)
- Real FANUC M-20iD/25 available from 2026-12-05; installed controller options unknown until we connect.
- The app and simulation run **on the PC connected to the robot**. **Standalone** app in this folder only; no other OMINISIGHT
  folder (MES_SYSTEM etc.) is changed or referenced at run time.
- **Read-only towards the robot.** Nothing in the app writes to the controller. (PC-driven motion via Stream Motion / RMI is
  out of scope unless you decide otherwise, as a separate tool.)
- Must work **offline**: all libraries, 3D models and the AI model stored locally.

## Stack (default choices; all already on this PC or installable once)
| Part | Choice | Why |
|---|---|---|
| Gateway + API | Python 3.10, asyncio, FastAPI + uvicorn, WebSocket | one process, already installed |
| Controller protocols | Our own small read-only clients: SNPX, HTTP, FTP (`ftplib`) | no paid SDK, no driver on the robot |
| Storage | SQLite (WAL, batched inserts), raw samples + 1 s aggregates + events; programs backup as files | no server to install; enough for one robot at 100 Hz [A] |
| UI | Static HTML + ES modules, three.js **vendored locally**, FANUC M-20iD/25 official meshes | no build step, offline |
| Charts | uPlot (small, fast for time series), vendored | 100k-point history plots |
| AI | Ollama (installed) with a local model; agent uses read-only tools over our API | offline; model choice in phase 3 |

## Folder layout (to create)
```
app/
  gateway/        collectors (snpx, http, ftp, simulator, replay), contract, ring buffer, ws hub, db writer
  api/            FastAPI routes: live ws, history, performance, health, backups, agent
  analytics/      cycles, utilisation, health indicators, drift/anomaly
  agent/          tools + prompt + Ollama client
  web/            index.html, js/, css/, vendor/ (three, uPlot), models/fanuc-m20id-25/
  data/           sqlite db, backups/, recordings/   (git-ignored, never shipped with customer data)
tools/
  probe_controller.py   day-1 read-only connection probe
docs/
```

---

## Day 1 (2026-12-05): connect and discover — before any coding against the robot
1. Network: PC and controller on the same subnet; note controller IP (TP: MENU → SETUP → Host Comm → TCP/IP).
2. Run `python tools/probe_controller.py <ip>` (read-only): ping, open ports (FTP 21, HTTP 80, Telnet 23, SNPX 18245,
   OPC UA 4840, RMI 16001), HTTP home page, FTP directory listing and download of `summary.dg` / version files.
   Writes a report to `data/probe/`.
3. From the report: installed options, software version, which channels are open → choose phase-1 channels.
4. On the TP (by the robot owner/integrator, not by our software): enable FTP/HTTP access if closed; if SNPX exists,
   set the `$SNPX_ASG` mapping for the fast block (joints, TCP, override, UO, chosen DI/DO, R[] counters).
5. Record 10 minutes of the robot running its normal program through whatever channel works → first real dataset.

Exit: we know the channels, their measured rates, and we have a real recording.

## Phase 1 · Data (gather, store, show live)
| # | Step | Proven by |
|---|---|---|
| 1.1 | Data contract (`sample`, `event`, `gateway_health`), source labels | unit tests |
| 1.2 | **Simulator** collector: M-20iD/25 pick-and-place with real kinematics + datasheet speeds, alarms, I/O, fault injection | runs without a robot; values within joint limits/speeds |
| 1.3 | Ring buffer + WebSocket hub (decimates to 30–60 Hz per client, newest-wins) | 2 browsers + a slow client, no gateway stall |
| 1.4 | SQLite writer (batched), retention, 1 s aggregates | 24 h soak on simulator: no loss, size as estimated |
| 1.5 | Live UI: 3D twin (official meshes, J2/J3 coupling), joint/TCP speed gauges, mode/program/line, I/O lamps, source badge | twin pose equals TP joint values on the real robot (photo/screen check at 5 poses) |
| 1.6 | **Real collectors** per day-1 result: SNPX fast poll (if available), HTTP slow poll, FTP files | measured Hz, jitter, missed polls shown on Gateway page |
| 1.7 | Recorder + replay (REPLAY label) | replay of the day-1 recording looks identical to live |

Exit: the real robot moves on screen live, with speeds, state and measured data rates; everything is stored.

## Phase 2 · Use (history, backups, MES functions, health)
| # | Step | Proven by |
|---|---|---|
| 2.1 | History page: timeline scrubber, twin replay, jump-to-alarm, export | alarm moment matches TP alarm history |
| 2.2 | Program backups via FTP (daily / on demand / on change), versioned, diff view | a deliberate program edit on TP shows as a diff |
| 2.3 | Cycle detection (from UO / register / program line), cycle-time stats, motion vs wait split | cycle count equals hand count over 30 min |
| 2.4 | Utilisation, downtime list (alarm reasons + manual reason), single-robot OEE, shift PDF | totals add up to clock time |
| 2.5 | Health indicators per axis (travel, reversals, peak speed/accel, path deviation vs golden cycle; current/torque if available) | stable on a steady program; react to an override change |
| 2.6 | Drift and anomaly detection, usage-based maintenance countdown | injected simulator faults detected; no alerts on 8 h normal data |

Exit: a customer can see what happened, how well the robot performs and how healthy it is, from stored real data.

## Phase 3 · Show (agent, polish, package)
| # | Step | Proven by |
|---|---|---|
| 3.1 | Agent tools (read-only) + local model via Ollama; answers with numbers and links to replay/charts | 20 scripted questions answered correctly from data; refuses anything that would write |
| 3.2 | Alarm-code reference (local table) for explanations | answers cite the code text |
| 3.3 | UI polish: OMINISIGHT look, dark/light, demo landing page | review with you |
| 3.4 | Demo script + one-click start (`start_demo.bat`), works with live robot, replay or simulator | full demo offline, cold start on a fresh boot |

## Risks and how we handle them
| Risk | Handling |
|---|---|
| SNPX not installed | Phase 1 runs on HTTP + FTP (slower, ~2–10 Hz [A]); twin interpolates; ask FANUC for the option price |
| No passive motor current / torque | Health uses motion-derived indicators; current added if an option/variable is found |
| Controller access protected (passwords, FTP off) | Owner enables on TP; we never bypass |
| PC network shared with plant | Gateway binds to the robot NIC + localhost only |
| Time on PC vs controller differs | Gateway timestamps; controller time stored for cross-check |

## Not in scope
Writing to the robot, motion control, safety functions, cloud, multi-robot (later), MES_SYSTEM integration (later, via the
same contract).
