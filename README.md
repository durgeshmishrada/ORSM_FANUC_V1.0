# ORSM · OMINISIGHT Robotic System Monitoring (FANUC M-20iD/25)

Standalone app for the PC connected to the robot: sign-in (same landing page as the OMINISIGHT MES), **Live** (connect
to the controller by IP + model, live 3D twin and data), **MES** (availability, motion, cycles, alarms from recorded
data), **Assistant** (local AI, read-only), **Users** (own password; admins manage users). Read-only towards the robot.
Works offline. Plan: [docs/](docs/).

## First start
```
python tools/db_setup.py                       # once: PostgreSQL :5400 role + database, writes .env
python tools/create_user.py omini_admin        # once: first admin (password typed by you)
cd frontend && npm install && npm run build    # once, and after front-end changes (needs internet only for npm install)
cd .. && python -m app                         # gateway + API + UI on http://127.0.0.1:8090
```
Alarm manual (once, and again for a new manual; repeatable, keeps admin corrections):
```
python tools/import_alarm_manual.py "Fanuc Robot Series R-30iB Mate + Mate Plus Maintenance Manual.pdf" --simplify
```
Sign in → Live → enter the controller IP and model → Connect. The app checks which interfaces answer (HTTP, FTP, SNPX,
Telnet, OPC UA) and starts reading. Day-1 check before that: `python tools/probe_controller.py <controller-ip>`.

The simulator is off. For tests only: `TWIN_ALLOW_SIMULATOR=1` and connect to the address `simulator`.

## Test
```
python -m pytest -p no:warnings
```
Tests use their own `pytest_*` users and delete only the rows they wrote (earlier simulator recordings stay).

## Layout
```
app/main.py                 FastAPI: auth, robot connect/disconnect, /ws/live, MES, assistant, users, serves frontend/dist
app/auth.py, users_api.py   sign-in (PBKDF2 passwords, signed tokens), roles: admin, engineer, operator, viewer
app/collectors/             fanuc_live.py (HTTP/FTP, read-only, parsers to fit on day 1), simulator.py (tests)
app/pipeline/               contract, deriver (speeds, events), hub (fan-out), writer (PostgreSQL)
app/mes.py, agent.py        MES summary from stored data; assistant (intent routing, facts + local Ollama model)
app/alarms.py               alarm manual lookup, plain-language versions (checked), recorded alarms, audit log
app/alarm_manual.py         reads the alarm entries of the FANUC maintenance manual PDF
app/db/migrations/          schema, applied automatically
frontend/                   React app; landing/sign-in, theme, styles and logo copied from MES_SYSTEM/frontend
tools/                      probe_controller.py, db_setup.py, create_user.py, import_alarm_manual.py
```

## Settings (environment or `.env`)
`TWIN_DB_DSN`, `TWIN_SECRET` (token key, generated), `TWIN_LIVE_POLL_HZ` (5), `TWIN_FTP_USER` / `TWIN_FTP_PASSWORD`,
`TWIN_UI_HZ` (30), `TWIN_RAW_RETENTION_DAYS` (14), `TWIN_HOST` (127.0.0.1), `TWIN_PORT` (8090), `TWIN_ALLOW_SIMULATOR` (0),
`TWIN_AI_MODEL` (llama3.2:3b), `TWIN_OLLAMA_URL`, `TWIN_AI_WARMUP` (1: load the model at start).
`.env` holds secrets: keep it private, never ship it.

## Data and licences
- FANUC M-20iD/25 meshes and URDF: FANUC `fanuc_description` @ `fb40c98`, Apache-2.0 (`frontend/public/models/fanuc-m20id-25/LICENSE`, `NOTICE`).
- Landing page, hologram, theme and logo: copied from OMINISIGHT `MES_SYSTEM/frontend` (own code).
- Simulated alarms use codes `SIM-xxx`, and sometimes real FANUC codes (SRVO-050/007/003) so the manual can be shown;
  all of them are marked source `simulated`.
- Alarm causes and remedies: FANUC R-30iB Mate/Mate Plus Maintenance Manual B-83525EN (FANUC's document, for use
  with your robot; check the licence before showing it to third parties). 125 codes, servo/safety alarms only; the
  full code list (INTP, MOTN, SYST …) is in FANUC's separate alarm code manual.
