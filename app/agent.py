"""AI assistant: read-only, offline (Ollama on this PC).

Every message is first classified:
- command   ("move the robot …")       -> refused; the assistant only reads
- smalltalk (hi, thanks, who are you …) -> instant fixed answer, no model, no data
- robot     (alarms, cycles, joints …)  -> compact FACTS from recorded data + local model, answer only from the facts
- general   (anything else, e.g. "what is OEE?") -> local model, short answer, no robot data, never invents robot numbers

Measured on the development laptop (4 GB GPU): llama3.2:3b runs fully on the GPU at ~48 tokens/s; qwen3:4b spills to
the CPU (~15 tokens/s) and writes its reasoning into the answer, so llama3.2:3b is the default (TWIN_AI_MODEL overrides).
"""
import json
from datetime import datetime
import os
import random
import re
import time
import urllib.error
import urllib.request

from app.db import pool
from app.mes import summary
from app.robot import m20id25 as robot

OLLAMA = os.environ.get('TWIN_OLLAMA_URL', 'http://127.0.0.1:11434')
PREFERRED = os.environ.get('TWIN_AI_MODEL', 'llama3.2:3b')
FALLBACKS = ('llama3.2:3b', 'qwen3:4b')
NUM_CTX = 4096
MAX_ANSWER_TOKENS = 320

# --- intent ------------------------------------------------------------------------------------------------------------
COMMAND = re.compile(r'^\s*(please\s+|can you\s+|could you\s+|pls\s+)?(move|jog|start|stop|run|abort|reset|set|change|'
                     r'restart|write|delete|turn (on|off)|switch (on|off)|power (on|off)|home)\b', re.I)
GREETING = re.compile(r'^\s*(hi+|hello+|hey+|hii+|namaste|namaskar|good (morning|afternoon|evening|day)|yo|greetings)\b'
                      r'[\s!.,]*(there|team|assistant|bot)?[\s!.,]*$', re.I)
HOW_ARE_YOU = re.compile(r"^\s*(how are you|how r u|how's it going|how are things|what'?s up|sup)\b[\s?!.]*$", re.I)
THANKS = re.compile(r'^\s*(thanks?|thank you|thx|ty|great|ok(ay)?|cool|nice|perfect|good job|well done)\b[\s!.,]*'
                    r'(thanks?|thank you|a lot|very much)?[\s!.]*$', re.I)
BYE = re.compile(r'^\s*(bye|goodbye|see you|good night|cya|later)\b[\s!.]*$', re.I)
WHO = re.compile(r'^\s*(who are you|what are you|what can you do|help|what do you do|how can you help( me)?|'
                 r'what (can|should) i ask( you)?|capabilities)\b[\s?!.]*$', re.I)
ROBOT_WORDS = re.compile(
    r'\b(robot|fanuc|m-?20|joint|axis|axes|j[1-6]|alarm|error|fault|stop+ed|stops?|downtime|cycle|cycles|speed|fast|slow|'
    r'status|state|program|line|override|mode|availability|oee|production|produc\w*|parts?|count|today|shift|hour|hours|'
    r'minutes?|running|idle|moving|tcp|position|pose|path|distance|connected|connection|data|recorded|history|'
    r'last|recent|now|current|currently|limit|hardest|busiest|wear|health|trend|performance|summary|summari[sz]e|report|'
    r'mes|record|simulat\w*|live|signal|gripper|i/o|io|telemetry|rate|hz)\b', re.I)

DEFINITION = re.compile(r"^\s*(what\s+(is|are|does)|what's|whats|explain|define|meaning of|tell me about|how does)\b", re.I)
ABOUT_THIS_ROBOT = re.compile(r"\b(this|our|my|the robot|robot'?s|current|currently|now|today|last|recent|shift|"
                              r"yesterday|recorded|its|it)\b", re.I)

CAPABILITIES = ('I can tell you, from the recorded data of the FANUC M-20iD/25:\n'
                '• what the robot is doing now (connection, position, speed)\n'
                '• alarms and stops, and how long it was stopped\n'
                '• cycles and cycle times, availability and moving time\n'
                '• which joint works hardest (peak speeds)\n'
                '• a short summary of the last hours or the shift\n'
                'I only read data: I cannot move, start, stop or change the robot.')
SMALLTALK = {
    'greeting': ['Hello! I\'m the ORSM assistant (OMINISIGHT Robotic System Monitoring). Ask me about the robot\'s status, alarms, cycles or joints.',
                 'Hi! How can I help with the robot today? For example: "Any alarms in the last 8 hours?"'],
    'how_are_you': ['I\'m running fine, thanks, locally on this PC. What would you like to know about the robot?'],
    'thanks': ['You\'re welcome! Anything else about the robot?', 'Glad to help. Ask me anytime.'],
    'bye': ['Goodbye! The data keeps recording while you\'re away.'],
    'who': [CAPABILITIES],
}

ROBOT_SPEC = ('Robot facts (FANUC M-20iD/25, 6-axis articulated arm): payload 25 kg, reach 1831 mm. J1 rotates the whole '
              'arm around the base (vertical axis); J2 swings the lower arm forward/back; J3 raises/lowers the upper arm; '
              'J4 rolls the forearm; J5 bends the wrist; J6 rotates the tool flange. Max joint speeds deg/s: J1 210, J2 '
              '210, J3 265, J4 420, J5 420, J6 720. TCP = tool centre point.')
SYSTEM_ROBOT = (
    'You are the ORSM assistant (OMINISIGHT Robotic System Monitoring) for one FANUC M-20iD/25 industrial robot, running offline in the plant. '
    'Answer ONLY from the FACTS below. If the facts do not contain the answer, say clearly what is not recorded. '
    'Never invent numbers, alarm codes or causes; call guesses "possible causes". If the data source is "simulated", '
    'say that the data is simulated. You are read-only: you cannot move, start, stop or change the robot. '
    'How hard a joint works = its peak speed as % of its own max speed (joint_load_ranking is already sorted, first = '
    'hardest). Copy counts exactly from the facts (alarms_sentence is exact). Never mention field names of the facts. Mention when the data was recorded '
    '(recorded_between) if the user asks about a time like "today". If data_note says the data is simulated, say so '
    'in one short phrase. Metrics that are not in the facts (e.g. OEE performance or quality) are "not recorded". '
    'If asked for OEE: give availability_pct and say performance and quality are not recorded. Time values are in '
    'seconds (recorded_s is how much data exists; never call un-recorded time idle). '
    'Answer in plain English, 2 to 5 short sentences; for a summary at most 6 short bullet points. Do not add a '
    '"key numbers" list. No preamble. ' + ROBOT_SPEC)
SYSTEM_GENERAL = (
    'You are the ORSM assistant (OMINISIGHT Robotic System Monitoring), running offline in a plant, for a FANUC M-20iD/25 robot. '
    'For general questions (manufacturing, robotics, OEE, maintenance concepts) give a short, correct answer in 2 to 4 '
    'sentences. For everyday or general-knowledge questions just answer briefly and correctly, in a friendly tone. '
    'You have NO robot data in this conversation: never state numbers, alarms or status of this robot; for those, '
    'invite the user to ask about the robot. No preamble. ' + ROBOT_SPEC)


FOLLOW_UP = re.compile(r"^\s*(and|also|so|then|but|why|how long|how many|how often|which|when)\b|"
                       r"\b(it|its|them|they|those|that|these|this one|which one)\b", re.I)


ALARM_CODE = re.compile(r'\b(SRVO|SYST|INTP|MOTN|PRIO|HOST|TPIF|FILE|MEMO|MCTL|PROG|SPOT|CVIS|DCS|SIM)\s?-?\s?(\d{1,4})\b',
                        re.I)


def classify(question, history=None):
    q = question.strip()
    if COMMAND.match(q):
        return 'command'
    for name, pattern in (('greeting', GREETING), ('how_are_you', HOW_ARE_YOU), ('thanks', THANKS), ('bye', BYE), ('who', WHO)):
        if pattern.match(q):
            return name
    if ALARM_CODE.search(q):
        return 'alarm_code'
    if DEFINITION.match(q) and not ABOUT_THIS_ROBOT.search(q):
        return 'general'
    if ROBOT_WORDS.search(q):
        return 'robot'
    # a short follow-up ("which of them happened more often?") continues a robot conversation
    if history and FOLLOW_UP.search(q) and len(q.split()) <= 15:
        return 'robot'
    return 'general'


# --- facts -------------------------------------------------------------------------------------------------------------
def facts(gateway, hours=8.0):
    """Facts as a dict (shown to the user) — the model gets a compact text rendering of it."""
    state = gateway.public_state() if gateway else {}
    latest = gateway.hub.latest if gateway and gateway.hub.latest else None
    data = {'robot': {'model': robot.MODEL, 'max_joint_speed_deg_s': robot.MAX_SPEED.tolist()},
            'connection': {k: state.get(k) for k in ('state', 'ip', 'source', 'read_error') if state.get(k) is not None}}
    if latest is not None and time.time() - latest.t < 5:
        data['now'] = {'age_s': round(time.time() - latest.t, 1), 'source': latest.source, 'status': latest.status,
                       'mode': latest.mode, 'program': latest.program, 'line': latest.line, 'override': latest.override,
                       'joints_deg': [round(v, 1) for v in latest.q], 'joint_speed_deg_s': [round(v, 1) for v in latest.qd or []],
                       'tcp_mm_deg': [round(v, 1) for v in latest.tcp or []], 'tcp_speed_mm_s': latest.tcp_speed}
    else:
        data['now'] = 'no live data at the moment'
    robot_id = state.get('robot_id') or (gateway.robot_id if gateway else None)
    try:
        if robot_id is None:
            with pool.cursor() as cur:
                cur.execute('SELECT robot_id FROM samples_1s ORDER BY t DESC LIMIT 1')
                row = cur.fetchone()
            robot_id = row['robot_id'] if row else None
        if robot_id:
            s = summary(robot_id, hours)
            if not s['data_seconds']:
                with pool.cursor() as cur:
                    cur.execute('SELECT max(t) AS t FROM samples_1s WHERE robot_id = %s', (robot_id,))
                    last = cur.fetchone()['t']
                data['last_hours'] = (f'NO robot data was recorded in the last {s["hours"]:g} hours, so alarms, cycles '
                                      f'and times for this period are unknown (not zero). Latest recorded data: '
                                      f'{_local(last.isoformat()) if last else "none"}. Now: {_local()}.')
                return data
            if s['sources'] and set(s['sources']) <= {'simulated'}:
                data['data_note'] = 'all recorded data is simulated (no real robot connected)'
            peaks = [(axis, v, round(100 * v / limit)) for axis, v, limit in
                     zip(robot.AXES, s['peak_joint_speed'], robot.MAX_SPEED.tolist()) if v is not None]
            by_code = {}
            for a in s['alarms']:
                by_code.setdefault(f"{a['code']} {a['message']}", 0)
                by_code[f"{a['code']} {a['message']}"] += 1
            data['last_hours'] = {
                'hours': s['hours'],
                'recorded_between': f"{_local(s.get('first_t'))} and {_local(s.get('last_t'))} (local time, now {_local()})",
                'data_sources': s['sources'], 'recorded_s': s['data_seconds'],
                'coverage_pct': s['coverage_pct'], 'moving_pct': s['moving_pct'], 'availability_pct': s['availability_pct'],
                'time_by_status_s': {r['status']: r['seconds'] for r in s['status_time']},
                'cycles': {k: s['cycles'][k] for k in ('count', 'median_s', 'best_s', 'mean_s', 'note')},
                'tcp_speed_mm_s': {'peak': s['tcp_speed_peak_mm_s'], 'average_while_moving': s['tcp_speed_avg_moving_mm_s']},
                'alarm_count': s['alarm_count'],
                'alarms_sentence': (f"{s['alarm_count']} alarms: " + ', '.join(f'{n} x {k}' for k, n in by_code.items())
                                    if by_code else 'no alarms'), 'stopped_s': s['stop_seconds'], 'tcp_path_m': s['path_m'],
                'joint_load_ranking': [f'{axis}: peak {v} deg/s = {pct}% of its max speed'
                                       for axis, v, pct in sorted(peaks, key=lambda x: -x[2])],
                'alarms_by_code': by_code,
                'alarms_latest': [f"{_local(a['t'])} {a['code']} {a['message']}, stopped {a['duration_s']} s"
                                  for a in s['alarms'][-5:]],
            }
            if s['alarms']:
                from app import alarms                  # late import: alarms imports this module
                last = alarms.get_code(s['alarms'][-1]['code'])
                data['last_alarm_manual'] = (
                    {'code': last['code'], 'title': last['title'], 'manual_page': last['page'],
                     'what_it_means_and_what_to_do': last['simple_text'] or
                     last['explanation'] + ' Actions: ' + ' | '.join(last['actions'])}
                    if last else f"{s['alarms'][-1]['code']} is not in the loaded alarm manual")
        else:
            data['last_hours'] = 'no robot data recorded yet'
    except pool.DatabaseUnavailable as error:
        data['database'] = f'not reachable: {error}'
    return data


def _local(iso=None):
    when = datetime.fromisoformat(iso).astimezone() if iso else datetime.now().astimezone()
    return when.strftime('%d %b %H:%M:%S') if iso else when.strftime('%d %b %H:%M')


def facts_text(data):
    """Compact JSON (no spaces) — about 1-2k tokens, so a small local model answers in seconds."""
    return json.dumps(data, default=str, separators=(',', ':'))[:7000]


# --- model -------------------------------------------------------------------------------------------------------------
_model_cache = {'name': None, 'checked': 0.0}


def available_model():
    if time.time() - _model_cache['checked'] < 30:
        return _model_cache['name']
    try:
        with urllib.request.urlopen(f'{OLLAMA}/api/tags', timeout=2) as response:
            names = {m['name'] for m in json.loads(response.read()).get('models', [])}
    except (OSError, ValueError):
        names = set()
    name = next((m for m in (PREFERRED, *FALLBACKS) if m in names), None)
    _model_cache.update(name=name, checked=time.time())
    return name


def _chat(model, messages, timeout=150):
    if model.startswith('qwen3') and messages and messages[-1]['role'] == 'user':
        messages = [*messages[:-1], {'role': 'user', 'content': messages[-1]['content'] + ' /no_think'}]
    body = json.dumps({'model': model, 'stream': False, 'think': False, 'keep_alive': '60m', 'messages': messages,
                       'options': {'temperature': 0.2, 'num_ctx': NUM_CTX, 'num_predict': MAX_ANSWER_TOKENS}}).encode()
    request = urllib.request.Request(f'{OLLAMA}/api/chat', data=body, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        reply = json.loads(response.read())
    text = reply.get('message', {}).get('content', '')
    return re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()


def warm_up():
    """Load the model into memory at start-up so the first question doesn't wait for it."""
    model = available_model()
    if model:
        try:
            _chat(model, [{'role': 'user', 'content': 'Reply with OK.'}], timeout=120)
        except (OSError, ValueError):
            pass
    return model


def _history(history):
    out = []
    for turn in (history or [])[-3:]:
        q, a = str(turn.get('q', ''))[:400], str(turn.get('a', ''))[:600]
        if q and a:
            out += [{'role': 'user', 'content': q}, {'role': 'assistant', 'content': a}]
    return out


def answer_alarm_codes(question):
    """Alarm-code questions are answered from the manual row (plain-language version cached in the database) and the
    recorded occurrences, not from the model's memory."""
    from app import alarms
    parts, used, model = [], [], None
    codes = list(dict.fromkeys(f'{f.upper()}-{int(n):03d}' for f, n in ALARM_CODE.findall(question)))[:3]
    for code in codes:
        try:
            row = alarms.get_code(code)
        except pool.DatabaseUnavailable:
            return {'answer': 'The database is not reachable, so I cannot look up the alarm manual.', 'facts': None,
                    'model': None}
        if not row:
            parts.append(f'{code} is not in the loaded alarm manual (FANUC R-30iB Mate maintenance manual, '
                         f'troubleshooting chapter). Please check the full FANUC alarm code list for it.')
            continue
        text = row['simple_text']
        if not text:
            text, info = alarms.simplify(code)
            model = info if text else model
        if not text:
            text = f"What happened: {row['explanation']}\nWhat to do:\n" + \
                   '\n'.join(f'{i}. {a}' for i, a in enumerate(row['actions'], 1))
        seen = alarms.recorded(24 * 30, code=code)['top']
        history = (f"Recorded on this robot: {seen[0]['count']} time(s) in the last 30 days, stopped "
                   f"{seen[0]['stop_s']:.0f} s in total." if seen else 'Not recorded on this robot in the last 30 days.')
        parts.append(f"{row['code']} · {row['title']}\n{text}\n{history}\n"
                     f"Source: {row['document']}, page {row['page']}.")
        used.append({k: row[k] for k in ('code', 'title', 'explanation', 'actions', 'notes', 'page')})
    return {'answer': '\n\n'.join(parts), 'facts': {'manual': used} if used else None,
            'model': model or ('manual' if used else None)}


# --- entry -------------------------------------------------------------------------------------------------------------
def ask(gateway, question, hours=8.0, history=None):
    question = (question or '').strip()[:1000]
    t0 = time.time()
    if not question:
        return {'answer': 'Please type a question.', 'facts': None, 'model': None, 'seconds': 0, 'intent': 'empty'}
    intent = classify(question, history)
    if intent == 'command':
        return {'answer': 'I can only read and explain data. I cannot move, start, stop, reset or change the robot. '
                          'Please use the teach pendant or the cell controls for that.',
                'facts': None, 'model': None, 'seconds': 0, 'refused': True, 'intent': intent}
    if intent in SMALLTALK:
        return {'answer': random.choice(SMALLTALK[intent]), 'facts': None, 'model': None, 'seconds': 0, 'intent': intent}

    if intent == 'alarm_code':
        return {**answer_alarm_codes(question), 'seconds': round(time.time() - t0, 1), 'intent': intent}

    model = available_model()
    fact_data = facts(gateway, hours) if intent == 'robot' else None
    if not model:
        return {'answer': 'The local AI model is not running (start Ollama).' +
                          (' Here are the facts I would use.' if fact_data else ''),
                'facts': fact_data, 'model': None, 'seconds': round(time.time() - t0, 1), 'intent': intent}
    if intent == 'robot':
        messages = [{'role': 'system', 'content': SYSTEM_ROBOT + '\nFACTS: ' + facts_text(fact_data)},
                    *_history(history), {'role': 'user', 'content': question}]
    else:
        messages = [{'role': 'system', 'content': SYSTEM_GENERAL}, *_history(history), {'role': 'user', 'content': question}]
    try:
        answer = _chat(model, messages)
    except (OSError, urllib.error.URLError, ValueError) as error:
        return {'answer': f'The local AI model did not answer ({error}).', 'facts': fact_data, 'model': model,
                'seconds': round(time.time() - t0, 1), 'intent': intent}
    answer = answer or 'I have no answer to that.'
    if fact_data and 'data_note' in fact_data and 'simulat' not in answer.lower():
        answer += '\n\n(Based on simulated data — no real robot connected.)'   # never let simulated pass as real
    return {'answer': answer, 'facts': fact_data, 'model': model,
            'seconds': round(time.time() - t0, 1), 'intent': intent}
