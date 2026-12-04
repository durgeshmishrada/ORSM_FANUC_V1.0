"""Alarm codes from the manual, recorded alarms joined to them, plain-language versions by the local model, audit log."""
import json
import re

from app import agent
from app.db import pool

CODE = re.compile(r'\b([A-Z]{3,4})\s?-\s?(\d{1,4})\b')
SIMPLE_SYSTEM = (
    'You rewrite one FANUC robot alarm entry from the maintenance manual for a machine operator. Use ONLY the entry. '
    'Do not add causes, parts or steps that are not in it. Keep every safety warning. Plain short words.\n'
    'Write exactly this format:\n'
    'What happened: <one or two sentences>\n'
    'What to do:\n1. <action 1, simplified>\n2. <action 2, simplified>\n... one numbered line per action, same order, '
    'same count. Write nothing else.')


def normalise(code):
    """'srvo 62', 'SRVO-62', 'SRVO-062' -> 'SRVO-062'."""
    m = CODE.search((code or '').upper().replace(' ', '-', 1) if code else '')
    return f'{m.group(1)}-{int(m.group(2)):03d}' if m else None


def get_code(code, cur=None):
    code = normalise(code)
    if not code:
        return None
    with pool.cursor() as c:
        c.execute('SELECT * FROM alarm_codes WHERE code = %s', (code,))
        row = c.fetchone()
        if not row:
            return None
        row = _public(row)
        # an entry that only says "see the description about SRVO-062" borrows that code's actions
        if not row['actions'] and row['see_also']:
            c.execute('SELECT code, actions FROM alarm_codes WHERE code = ANY(%s)', (row['see_also'],))
            for ref in c.fetchall():
                if ref['actions']:
                    row['actions'] = ref['actions']
                    row['actions_from'] = ref['code']
                    break
    return row


def _public(row):
    row = dict(row)
    for key in ('simple_at', 'updated_at'):
        row[key] = row[key].isoformat() if row.get(key) else None
    return row


def search(text='', limit=200):
    text = (text or '').strip()
    with pool.cursor() as cur:
        if not text:
            cur.execute('SELECT code, title, facility, page, simple_text IS NOT NULL AS simplified FROM alarm_codes '
                        'ORDER BY facility, number LIMIT %s', (limit,))
        else:
            code = normalise(text)
            cur.execute("""
                SELECT code, title, facility, page, simple_text IS NOT NULL AS simplified FROM alarm_codes
                WHERE code = %(code)s OR code ILIKE %(like)s OR title ILIKE %(like)s OR explanation ILIKE %(like)s
                ORDER BY (code = %(code)s) DESC, facility, number LIMIT %(n)s""",
                        {'code': code, 'like': f'%{text}%', 'n': limit})
        return cur.fetchall()


def _entry_text(row):
    parts = [f"{row['code']} {row['title']}", f"Explanation: {row['explanation']}"]
    parts += [f'Action {i}: {a}' for i, a in enumerate(row['actions'], 1)]
    parts += [f'Note: {n}' for n in row['notes']]
    return '\n'.join(parts)


_STOP = {'the', 'and', 'that', 'this', 'with', 'whether', 'check', 'from', 'into', 'there', 'which', 'have', 'been',
         'will', 'when', 'then', 'also', 'such', 'than', 'they', 'them', 'their', 'your', 'corresponding'}


def _words(text):
    return {w for w in re.findall(r'[a-z0-9$_.]+', text.lower()) if len(w) > 3 and w not in _STOP}


def _keeps_meaning(manual, reworded):
    key = _words(manual)
    return not key or len(key & _words(reworded)) / len(key) >= 0.6 and \
        reworded.lower().startswith('replace') == manual.lower().startswith('replace')


def compose_simple(row, raw):
    """Model output -> stored text. The model only rewords; code keeps the facts:
    - steps: the model's version only if it has exactly the manual's number of steps, else the manual's own steps;
    - safety: the manual's notes word for word (a small model drops or invents warnings)."""
    raw = raw or ''
    happened = re.search(r'What happened:\s*(.+?)(?:\n\s*\n|\n\s*What to do|\n\s*\d+[.)]|$)', raw, re.S | re.I)
    steps = re.findall(r'^\s*\d+[.)]\s*(.+)$', raw, re.M)
    if not happened and not steps:
        return None
    actions = row['actions']
    if len(steps) != len(actions):
        steps = actions
    else:   # each reworded step must keep the key words of its manual step, else the manual's wording is used
        steps = [s if _keeps_meaning(a, s) else a for a, s in zip(actions, steps)]
    lines = [f"What happened: {' '.join(happened.group(1).split()) if happened else row['explanation']}"]
    if steps:
        lines += ['What to do' + (f" (steps of {row['actions_from']})" if row.get('actions_from') else '') + ':']
        lines += [f'{i}. {s.strip()}' for i, s in enumerate(steps, 1)]
    else:
        lines += ['What to do: the manual gives no steps for this code.']
    lines += ['Safety (from the manual): ' + ' '.join(row['notes'])] if row['notes'] else []
    return '\n'.join(lines)


def simplify(code, force=False):
    """Plain-language version of one manual entry, cached in the row. Returns (text, model) or (None, reason)."""
    row = get_code(code)
    if not row:
        return None, 'code not in the manual'
    if row['simple_text'] and not force:
        return row['simple_text'], row['simple_model']
    model = agent.available_model()
    if not model:
        return None, 'the local AI model is not running'
    raw = agent._chat(model, [{'role': 'system', 'content': SIMPLE_SYSTEM},
                              {'role': 'user', 'content': _entry_text(row)}], timeout=120)
    text = compose_simple(row, raw)
    if not text:
        return None, 'the model gave no answer'
    with pool.cursor() as cur:
        cur.execute('UPDATE alarm_codes SET simple_text = %s, simple_model = %s, simple_at = now() WHERE code = %s',
                    (text, model, row['code']))
    return text, model


def simplify_missing(progress=None):
    with pool.cursor() as cur:
        cur.execute('SELECT code FROM alarm_codes WHERE simple_text IS NULL ORDER BY facility, number')
        codes = [r['code'] for r in cur.fetchall()]
    done = 0
    for code in codes:
        text, _ = simplify(code)
        if text:
            done += 1
            if progress:
                progress(code)
    return done


def update_code(code, fields, username):
    """Admin correction of a manual row; marked origin='admin' so a re-import keeps it."""
    allowed = {k: v for k, v in fields.items() if k in ('title', 'explanation', 'actions', 'notes')}
    if not allowed:
        return get_code(code)
    sets = ', '.join(f'{k} = %({k})s' for k in allowed)
    params = {**{k: json.dumps(v) if k in ('actions', 'notes') else v for k, v in allowed.items()},
              'code': normalise(code), 'by': username}
    with pool.cursor() as cur:
        cur.execute(f"UPDATE alarm_codes SET {sets}, origin = 'admin', updated_at = now(), updated_by = %(by)s, "
                    "simple_text = NULL, simple_model = NULL, simple_at = NULL WHERE code = %(code)s", params)
        if cur.rowcount:
            audit(username, 'alarm_code_edited', params['code'], {'fields': sorted(allowed)}, cur=cur)
    return get_code(code)


# --- recorded alarms ---------------------------------------------------------------------------------------------------
def recorded(hours=24.0, robot_id=None, code=None, limit=500):
    """Alarms raised by the robot in the period, each paired with its clear and joined to the manual."""
    hours = max(0.25, min(float(hours), 24 * 90))
    with pool.cursor() as cur:
        cur.execute("""
            SELECT e.t, e.type, e.robot_id, e.source, e.code, e.message, e.data
            FROM events e
            WHERE e.type IN ('alarm', 'alarm_clear') AND e.t > now() - make_interval(secs => %(s)s)
              AND (%(r)s::text IS NULL OR e.robot_id = %(r)s) AND (%(c)s::text IS NULL OR e.code = %(c)s)
            ORDER BY e.t""", {'s': hours * 3600, 'r': robot_id, 'c': normalise(code) if code else None})
        rows = cur.fetchall()
        cur.execute('SELECT code, title FROM alarm_codes WHERE code = ANY(%s)', (list({r['code'] for r in rows if r['code']}),))
        manual = {r['code']: r['title'] for r in cur.fetchall()}
    out, open_ = [], {}
    for r in rows:
        key = (r['robot_id'], r['code'])
        if r['type'] == 'alarm':
            entry = {'t': r['t'].isoformat(), 'robot_id': r['robot_id'], 'source': r['source'], 'code': r['code'],
                     'message': r['message'], 'severity': (r['data'] or {}).get('severity'), 'cleared': None,
                     'duration_s': None, 'in_manual': r['code'] in manual, 'manual_title': manual.get(r['code'])}
            out.append(entry)
            open_[key] = (entry, r['t'])
        elif key in open_:
            entry, started = open_.pop(key)
            entry['cleared'] = r['t'].isoformat()
            entry['duration_s'] = round((r['t'] - started).total_seconds(), 1)
    out = out[-limit:]
    top = {}
    for a in out:
        t = top.setdefault(a['code'], {'code': a['code'], 'title': a['manual_title'] or a['message'], 'count': 0,
                                       'stop_s': 0.0, 'in_manual': a['in_manual'], 'last': None})
        t['count'] += 1
        t['stop_s'] = round(t['stop_s'] + (a['duration_s'] or 0), 1)
        t['last'] = a['t']
    return {'hours': hours, 'alarms': list(reversed(out)),
            'top': sorted(top.values(), key=lambda x: (-x['count'], -x['stop_s']))}


def parse_simple(text):
    """Stored plain-language text -> (what happened, [steps], safety)."""
    if not text:
        return None, [], None
    happened = re.search(r'^What happened:\s*(.+)$', text, re.M)
    safety = re.search(r'^Safety \(from the manual\):\s*(.+)$', text, re.M)
    return (happened.group(1).strip() if happened else None, re.findall(r'^\d+\.\s*(.+)$', text, re.M),
            safety.group(1).strip() if safety else None)


def active():
    """Alarms raised and not cleared in the current robot session (since the last connect), with cause and remedy.
    They stay until the robot reports the clear; a new connection starts a new session."""
    with pool.cursor() as cur:
        cur.execute("SELECT robot_id, t FROM robot_connections WHERE action = 'connect' ORDER BY t DESC LIMIT 1")
        session = cur.fetchone()
        if not session:
            return {'robot_id': None, 'alarms': []}
        cur.execute("""
            SELECT DISTINCT ON (code) code, type, t, message, source FROM events
            WHERE robot_id = %s AND t >= %s AND type IN ('alarm', 'alarm_clear') AND code IS NOT NULL
            ORDER BY code, t DESC""", (session['robot_id'], session['t']))
        latest = [r for r in cur.fetchall() if r['type'] == 'alarm']
    out = []
    for r in sorted(latest, key=lambda x: x['t'], reverse=True):
        row = get_code(r['code'])
        happened, steps, safety = parse_simple(row['simple_text'] if row else None)
        out.append({'code': r['code'], 'message': r['message'], 't': r['t'].isoformat(), 'source': r['source'],
                    'in_manual': bool(row), 'title': row['title'] if row else r['message'],
                    'cause': happened or (row['explanation'] if row else None),
                    'solution': steps or (row['actions'] if row else []),
                    'safety': safety or (' '.join(row['notes']) if row and row['notes'] else None),
                    'page': row['page'] if row else None, 'simplified': bool(happened)})
    return {'robot_id': session['robot_id'], 'alarms': out}


# --- audit -------------------------------------------------------------------------------------------------------------
def audit(actor, action, target=None, detail=None, cur=None):
    """Append one audit record. Never raises into the caller: an audit failure must not block a sign-in."""
    sql = 'INSERT INTO audit_log (actor, action, target, detail) VALUES (%s, %s, %s, %s)'
    args = (actor, action, target, json.dumps(detail or {}, default=str))
    try:
        if cur is not None:
            cur.execute(sql, args)
        else:
            with pool.cursor() as c:
                c.execute(sql, args)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger('twin.audit').exception('audit write failed: %s %s', action, target)


def trail(hours=24.0, kinds=None, text=None, limit=1000):
    """Everything that happened, newest first: app actions (audit_log), robot connections, robot events."""
    hours = max(0.25, min(float(hours), 24 * 90))
    kinds = set(kinds or ('app', 'connection', 'alarm', 'robot'))
    like = f'%{text.strip()}%' if text and text.strip() else None
    parts, params = [], {'s': hours * 3600, 'like': like, 'n': limit}
    if 'app' in kinds:
        parts.append("""SELECT t, 'app' AS kind, action, actor, target, NULL::text AS robot_id, detail::text AS detail
                        FROM audit_log WHERE t > now() - make_interval(secs => %(s)s)""")
    if 'connection' in kinds:
        parts.append("""SELECT t, 'connection', action, username, controller, robot_id, detail::text
                        FROM robot_connections WHERE t > now() - make_interval(secs => %(s)s)""")
    if 'alarm' in kinds:
        parts.append("""SELECT t, 'alarm', type, source, code, robot_id, message
                        FROM events WHERE type IN ('alarm', 'alarm_clear') AND t > now() - make_interval(secs => %(s)s)""")
    if 'robot' in kinds:
        parts.append("""SELECT t, 'robot', type, source, code, robot_id, message
                        FROM events WHERE type IN ('program_change', 'mode_change', 'status_change')
                          AND t > now() - make_interval(secs => %(s)s)""")
    if not parts:
        return []
    sql = f"""SELECT * FROM ({' UNION ALL '.join(parts)}) x (t, kind, action, actor, target, robot_id, detail)
              WHERE %(like)s::text IS NULL OR concat_ws(' ', action, actor, target, robot_id, detail) ILIKE %(like)s
              ORDER BY t DESC LIMIT %(n)s"""
    with pool.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    for r in rows:
        r['t'] = r['t'].isoformat()
    return rows
