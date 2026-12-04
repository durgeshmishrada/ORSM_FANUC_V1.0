# 01 · FANUC M-20iD/25: what data we can get, and how

Status: draft for review, 2026-12-04. Robot: FANUC M-20iD/25 (25 kg, 1831 mm reach, controller R-30iB Plus).
Purpose: the input for the demo / prototype "live digital twin + MES + agentic AI" for one FANUC robot.

Legend for every figure in this file: **[F]** stated by FANUC · **[3P]** stated by a third party (SDK vendor, forum) ·
**[A]** our assumption, to be measured on the real controller. Nothing marked [3P] or [A] may be quoted to a customer as a fact.

---

## 1. The key fact: the controller does not speak WebSocket

A FANUC controller exposes its data through FANUC protocols (below). **WebSocket is our side**: a gateway program on a PC
next to the robot reads the controller and pushes the data to the browser over WebSocket.

```
R-30iB Plus controller ──(SNPX / HTTP / FTP / OPC UA / Stream Motion)──► OMINISIGHT gateway (PC) ──WebSocket──► browser UI
                                                                              │
                                                                              └──► database (history), MES events, AI agent
```

So "what can we get over the WebSocket" = "what the gateway can read from the controller". That depends on
**which software options are installed on that controller**. This is the first thing to check on the real robot.

## 2. The second key fact: fast interfaces take control of the robot

| Interface | Passive (robot keeps running its own program)? |
|---|---|
| Stream Motion (J519) | **No.** Status packets come while a TP program is inside an `IBGN start … IBGN end` block, i.e. while the PC is commanding motion. Needs AUTO mode and 100 % override. [3P] |
| Remote Motion Interface, RMI (R912) | **No.** Needs the TP disabled and AUTO mode; the PC drives the robot. [F][3P] |
| SNPX, HTTP/CGTP, FTP, Telnet, OPC UA, fieldbus via PLC | **Yes.** Read-only monitoring of a robot running its normal production program. |

Consequence for the demo:
- **Live twin of a producing robot** → passive interfaces only (SNPX as the fast channel). Rate to be measured [A].
- **Stream Motion's 2–8 ms data with motor currents** is only available in a dedicated demo mode where *our PC moves the robot*
  (e.g. a showcase motion on a demo robot). Useful for a high-frequency showcase, not for monitoring a customer's line.

Safety rule (same as the MES): the product is **read-only**. Motion and safety interlocks stay in the controller/PLC. Any
demo mode that commands motion is a separate, clearly labelled tool, used only with the robot owner's written OK.

---

## 3. Interfaces (data channels)

| # | Channel | Controller option | Typical latency / rate | Passive | Main use for us |
|---|---|---|---|---|---|
| A | **SNPX** (HMI Device, GE-SRTP based, TCP 18245 [A]) | R553 on FANUC America controllers; R651 / standard on FANUC Ltd controllers [3P] | "~2 ms" per request [3P]; realistic poll rate 50–250 Hz [A] | Yes | **Fast channel:** joints, TCP pose, registers, I/O, alarms, selected system variables |
| B | **HTTP web server / CGTP** (built-in) | none [3P] | ~50 ms per request [3P] | Yes | Program status, registers with comments, I/O, current position, batch variable reads |
| C | **FTP** (MD: device, built-in) | none [3P] | ~100 ms per file [3P] | Yes, read-only | Diagnostics files, **alarm history**, variable files, **full program backups** |
| D | **Telnet KCL** (built-in, legacy, unencrypted) | none [3P] | ~30 ms [3P] | Yes (read use only) | Fallback for single variables; avoid in production |
| E | **OPC UA server** | separate IIoT option or part of R887 Advanced EtherNet/IP Scanner package; sources disagree [F] | not published | Yes | Standard IIoT access: model, alarms, motion data, I/O [F]. Good for customers who already run OPC UA |
| F | **Stream Motion** (UDP 60015) | J519 (or S636 External Control Package = J519 + R912) [F] | **2, 4 or 8 ms** cycle [3P] | **No** | High-frequency showcase: servo position + motor currents of all axes + 16-bit I/O blocks |
| G | **RMI** (TCP 16001) | R912 [F] | not published | **No** | Only for a PC-driven demo program; reads TCP speed, status, registers |
| H | **Fieldbus I/O to a PLC** (EtherNet/IP, PROFINET, CC-Link IE) | adapter options | PLC scan (1–10 ms) [A] | Yes | Cycle signals and part counts as the line PLC sees them; reuses the MES PLC path (SLMP) |
| I | **FANUC ZDT** (FANUC's own predictive-maintenance service) | ZDT licence; collector runs as a container on the customer's server [F] | n/a | Yes | Reducer diagnosis, motor torque analysis, grease, servo-off log [F]. A partner/benchmark, not our data path |

Minimum controller software for FANUC's own ROS 2 driver (uses F + G): R-30iB Plus V9.40P/81 or later [F]. That's a useful
reference for the firmware level we should expect.

Developer access without a real robot: **ROBOGUIDE** (FANUC's virtual controller) serves FTP/HTTP/Telnet and can be
licensed with SNPX for testing [3P][A, to confirm which options our ROBOGUIDE licence has].

---

## 4. Data catalogue: everything we can read

Rate column = the best passive rate we expect. **Bold** = needed for the first demo.

### 4.1 Motion and position
| Data | Channel | Rate | Notes |
|---|---|---|---|
| **Joint angles J1–J6** (deg) | A (mapped variable), B, C `curpos.dg`; F at 2–8 ms (non-passive) | 50–250 Hz [A] | Teach-pendant terms: FANUC J3 is measured from the horizontal (J2/J3 interaction); the twin draws J3 + J2 |
| **TCP pose X Y Z W P R** in world / user frame | A, B, C `curpos.dg` | 50–250 Hz [A] | Per UFRAME/UTOOL in use |
| **Joint speed, TCP speed** | derived from positions; TCP speed also via G | same as positions | Differentiating 100 Hz positions gives a usable speed; noisy below ~20 Hz [A] |
| Acceleration, jerk | derived | — | For smoothness / vibration indicators |
| Active UTOOL / UFRAME numbers and values | A, B, C variable files | on change | |
| **Speed override %** (`$MCR.$GENOVERRIDE`) | A, B, D | 1–10 Hz | |
| Payload schedule in use | B, C | on change | Relevant for current/torque baselines |
| Servo position + motor current, all axes | **F only** | 2–8 ms | Non-passive (see §2) |

### 4.2 Robot and program state
| Data | Channel | Rate |
|---|---|---|
| **Mode** T1 / T2 / AUTO, **servo ready**, **TP enabled**, fault, hold, E-stop | A (UO signals), B, C `summary.dg` | 10–50 Hz |
| **Running program, line number, task status** (running / paused / aborted) | A (mapped), B, D | 5–20 Hz |
| Program list on the controller | B, C | on demand |
| Robot model, serial number, software version, **installed options** | C (`summary.dg` features, system files), E | at connect |

### 4.3 Alarms and events
| Data | Channel | Rate |
|---|---|---|
| **Active alarms** (code, e.g. SRVO-050 collision; text; severity) | A, B, E | 1–10 Hz |
| **Alarm history** with timestamps | C (alarm log files on MD:) | on demand / every few minutes |
| Collision-detect trips, servo-off events | from alarms (SRVO-050 etc.) | event |

### 4.4 I/O and registers
| Data | Channel | Rate |
|---|---|---|
| **DI / DO, RI / RO** (gripper, part present, clamp) | A, B, C `iostate.dg`; F (16-bit blocks) | 20–100 Hz |
| **UI / UO** (cycle start, prog run, fault, cmd enable) | A, B | 20–100 Hz |
| GI / GO, AI / AO, flags | A, B | 10–50 Hz |
| **Numeric registers R[]** (cycle count, part count, recipe), position registers PR[], string registers SR[] | A, B, C variable files | 5–20 Hz |

### 4.5 Safety signals (monitor only)
External E-stop, TP E-stop, deadman, fence open, SOP E-stop, servo-off detect: C `sftysig.dg`, B [3P]. Shown in the UI as
status; never acted on by our software.

### 4.6 Health and maintenance data
| Data | Channel | Status |
|---|---|---|
| Motor current per axis | F (non-passive); passive access through a system variable via A/B **to be confirmed** on the controller | [A] |
| Disturbance torque per axis (collision-guard view) | system variables via A/B, **name to be confirmed** | [A] |
| Servo-on time, power-on time, operating hours | system variables via A/B/C, **names to be confirmed** | [A] |
| Reducer diagnosis, grease life, torque trends | FANUC ZDT [F] | Option, FANUC service |
| Controller and cabinet temperatures, fan status | not confirmed as readable | [A] |

### 4.7 Files (FTP, on demand)
| File | Content |
|---|---|
| `summary.dg` | Current position, installed features, I/O, program states, safety [3P] |
| `curpos.dg` | Joint, world and user-frame position per group [3P] |
| `iostate.dg` | All I/O states [3P] |
| `sftysig.dg` | Safety signal states [3P] |
| `*.va` (`numreg.va`, `posreg.va`, `strreg.va`, `system.va`) | Register and system-variable dumps [3P] |
| Alarm log files | Alarm history (exact file names to confirm on the controller) [A] |
| `*.tp`, `*.ls`, `*.sv`, `*.va` | **Program and settings backup** (the robot's own files) |

---

## 5. What "high-speed" can honestly mean here

| Need | Rate the eye/analysis needs | Source |
|---|---|---|
| Smooth 3D twin | 30–60 Hz on screen (interpolated) | SNPX positions at ≥ 50 Hz [A] |
| Speed / acceleration plots | 50–100 Hz | SNPX positions |
| Cycle, I/O, alarms, part count | 10–50 Hz, events timestamped | SNPX + HTTP |
| Motor-current signatures for health | 125–500 Hz | Stream Motion (non-passive demo) or confirmed passive variable |
| Vibration / bearing analysis | kHz | **Not available from the controller**; needs an add-on accelerometer [A] |

Plan for measuring: in phase 1 the gateway logs, per channel, the achieved rate, the jitter and the missed polls. We publish
those numbers, not the vendor's.

## 6. Questions only you can answer

1. Do we have a **real M-20iD/25 with R-30iB Plus** for the demo, or do we start on **ROBOGUIDE**? Which software version?
2. Which **options** are installed (SNPX R553/R651, OPC UA, J519, R912, ZDT)? The `summary.dg` features list tells us in one read.
3. Is a **PC-driven motion demo** (Stream Motion / RMI) wanted at all, on a robot we own? Otherwise we stay purely passive.
4. Should the demo **reuse the MES_SYSTEM backend** (event contract, MQTT, TimescaleDB, AI assistant) or be a self-contained
   small app that later plugs into it? See 02, §7.

## Sources

- FANUC ROS 2 driver, system requirements and quick start: <https://fanuc-corporation.github.io/fanuc_driver_doc/main/docs/environment/system_requirements.html>, <https://fanuc-corporation.github.io/fanuc_driver_doc/main/docs/quick_start/quick_start.html>
- FANUC America, OPC UA (tech transfer): <https://techtransfer.fanucamerica.com/tech-transfer/opc-ua>; HMI Device (SNPX): <https://www.fanucamerica.com/products/software/robot/hmi-device-snpx>
- FANUC ZDT: <https://www.fanucamerica.com/products/robots/zdt-zero-down-time>, <https://www.fanuc.co.jp/en/product/catalog/pdf/robot/ZDT(E)-05.pdf>
- Third party (UnderAutomation FANUC SDK docs): <https://github.com/underautomation/Fanuc.py>, <https://underautomation.com/fanuc/documentation/stream-motion>, <https://underautomation.com/fanuc/documentation/ftp-diagnostics>, <https://underautomation.com/fanuc/documentation/read-write-system-variables>, <https://underautomation.com/fanuc/documentation/rmi>
- Third party SNPX driver (Python, R553): <https://gh.r-mj.com/yNosGR/Fanuc_GESRTP_Driver>; SNPX mapping notes: <https://industrialmonitordirect.com/blogs/knowledgebase/fanuc-r30ib-hmi-connection-snpx-option-configuration-guide>
- FANUC M-20iD/25 product page (specs): <https://www.fanucamerica.com/products/robot/m-20id-25>
