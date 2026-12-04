# 04 · Alarm codes, alarm manual and audit trail — plan

Legend: [F] FANUC documentation · [3P] third party · [A] assumption, to be confirmed on the real controller.

**Status 2026-12-05.** Steps 1–6 are built. The manual B-83525EN gives **125 alarm codes**; all of its troubleshooting
entries are SRVO, plus one PRIO. They are imported into `alarm_codes`.

Built:
- the `/alarms` page, with three tabs: robot alarms, alarm manual and audit trail;
- an append-only `audit_log`;
- plain-language text from the local model, checked against the manual. Steps that change meaning fall back to the
  manual's wording, and warnings are copied word for word;
- assistant answers for alarm codes.

Open:
- step 7 (fit the `errall.ls` parser on the real robot);
- an alarm banner on the Live page;
- codes outside this manual (INTP, MOTN, SYST …) need FANUC's alarm code manual.

## 1. Can we get the error code?

Yes, but not from a WebSocket on the robot. The R-30iB controller has no WebSocket. The app reads the alarms
itself and pushes them to the browser over **our** WebSocket (`/ws/live`), as it already does for joints.

| Channel | What it gives | State in the app |
|---|---|---|
| HTTP/FTP `MD:errall.ls` (alarm history) | code (e.g. `SRVO-062`), message, time, severity [A] | **already read every 5 s**, stored as `alarm` events. Parser not yet checked against a real file |
| HTTP `MD:` other diagnostic files (active alarms) | currently active alarms | to add after the probe shows which files exist [A] |
| SNPX (R553/R651 option) | active alarm list, fast (1–10 Hz) | only if the option is installed |
| OPC UA | alarms as standard events | only if the option is installed |

Day-1 check on the real robot: run `tools/probe_controller.py` and open `/api/robot/raw` to see the real
`errall.ls` text. Then fit the parser. Needed fixes:
- code numbers can have 4 digits, so `\d{3}` becomes `\d{3,4}`;
- read the severity and cause code columns;
- use the controller's own timestamp;
- skip duplicates when the same history is read again.

## 2. Alarm manual in the database

New table `alarm_codes`, one row per code:

| column | example |
|---|---|
| code (PK) | `SRVO-062` |
| facility, number | `SRVO`, 62 |
| title | BZAL alarm |
| severity | WARN / PAUSE / STOP / SERVO / ABORT / SYSTEM |
| cause | text from the manual |
| remedy | text from the manual (steps) |
| category | servo, motion, program, safety, I/O, system… (from the facility code) |
| source_doc, page | manual name and page, so every answer can be checked |
| updated_by, updated_at | |

Import: `tools/import_alarm_manual.py <file>` reads the manual and loads it repeatably (upsert):
- it reports how many codes were read and lists the lines it could not read;
- nothing is invented: a code without a cause or remedy in the manual stays empty.

An admin can correct or add a row on the page (for example a plant-specific fix).

## 3. Recording every alarm

- Every alarm from the robot is stored with its time, code, message, severity and source (live/simulated), and
  the time it was cleared. The `events` table already does this.
- New view `alarm_log`: each alarm paired with its clear (stop duration) and joined to `alarm_codes` (cause,
  remedy). Codes not found in the manual are listed as "not in manual" so the manual can be completed.

## 4. New page: Audit trail (`/audit`)

One time-ordered list of everything that happened, from the database:
- robot alarms and clears (with cause and remedy from the manual);
- robot connects and disconnects, and failed connects (who, IP);
- sign-ins, failed sign-ins, user created, role changed, user disabled, password changed (who did it);
- program and mode changes reported by the robot.

Features:
- filters: time range, type, code, user, robot; text search;
- a row opens the alarm card: cause, remedy, manual page, previous occurrences, and total stop time for that code;
- top-alarms table: count and stop time per code;
- export to CSV for the report.

The audit table is **append-only**: a database trigger refuses UPDATE and DELETE, so the trail can be trusted.

Permissions: new `audit.read` for admin, engineer and operator; `alarms.edit` (manual corrections) for admin only.

## 5. Use elsewhere

- **Live page:** an alarm banner with code, title and the first remedy step.
- **MES page:** alarm codes link to their card.
- **Assistant:** "what does SRVO-062 mean?" or "how do I fix the last alarm?" answers from the manual row only, and
  names the manual page.

## 6. Steps (each one tested before the next)

1. Migration 003: `alarm_codes`, `audit_log` (append-only trigger), `alarm_log` view. Tests: insert works,
   update and delete are refused.
2. Write audit records from sign-in, users, connections and alarms. Tests per action.
3. Manual importer, once the manual file is here. Test on the real file; report codes read and lines skipped.
4. API: `/api/audit`, `/api/alarms/codes/{code}`, `/api/alarms/top`, CSV export. Tests incl. role refusals.
5. Audit page + alarm card + Live banner; rebuild; check in the browser.
6. Assistant: alarm-code questions answered from the manual.
7. On the real robot: fit the `errall.ls` parser from the raw text; confirm alarms arrive and are recorded.

## 7. Open points

- Manual format: PDF (text or scanned?), Excel or Word. This decides the importer. A scanned PDF needs OCR and
  manual checking.
- If it is FANUC's own alarm manual, it is fine for use on this plant PC. Showing it to customers is
  a licensing question for you.
