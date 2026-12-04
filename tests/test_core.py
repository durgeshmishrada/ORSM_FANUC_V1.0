"""Kinematics, simulator and deriver: no database, no network."""
import numpy as np
import pytest

from app.collectors.simulator import P, PROGRAM, Simulator
from app.pipeline.contract import Sample
from app.pipeline.derive import Deriver
from app.robot import m20id25 as robot


@pytest.mark.parametrize('q, expected', [
    ([0, 0, 0, 0, 0, 0], [1055, 0, 1055, 180, -90, 0]),     # FANUC home: forearm level, tool forward
    ([0, 0, 0, 0, -90, 0], [965, 0, 965, 180, 0, 0]),       # tool pointing down
    ([90, 0, 0, 0, 0, 0], [0, 1055, 1055, -90, -90, 0]),
    ([0, 30, 0, 0, 0, 0], [1475, 0, 942.46, 180, -90, 0]),  # J2 alone keeps the forearm level (J2/J3 interaction)
])
def test_forward_kinematics(q, expected):
    assert np.allclose(robot.forward(q)[1], expected, atol=0.05)


def test_limits():
    assert robot.within_limits([0] * 6)
    assert not robot.within_limits([171, 0, 0, 0, 0, 0])
    assert not robot.within_limits([0, 160, 70, 0, 0, 0])  # drawn J3 = 230 > 220


def run_sim(seconds, fault_rate, seed):
    sim = Simulator('t', 100, fault_rate=fault_rate, seed=seed)
    deriver = Deriver()
    program = sim._program()
    samples, events, alarms = [], [], []
    for k in range(int(seconds * 100)):
        next(program)
        alarms += [kind for kind, *_ in sim.pending_events]
        sim.pending_events.clear()
        q = [float(v) for v in sim.q]
        s = Sample(t=k * 0.01, robot_id='t', source='simulated', q=q, tcp=robot.forward(q)[1], status=sim.status,
                   program=PROGRAM, line=sim.line, dio=sim.dio, registers=dict(sim.registers))
        events += deriver.process(s)
        samples.append(s)
    return sim, samples, events, alarms


def test_simulator_stays_in_limits_and_speeds():
    _, samples, _, _ = run_sim(120, 0.2, seed=3)
    assert all(robot.within_limits(s.q) for s in samples)
    peak = np.max(np.abs([s.qd for s in samples]), axis=0)
    assert np.all(peak <= robot.MAX_SPEED * 0.55 + 0.5), peak


def test_cycles_counted_once_and_registers_agree():
    sim, _, events, _ = run_sim(120, 0.0, seed=4)
    cycle_events = [e for e in events if e.type == 'cycle_end']
    assert len(cycle_events) >= 10
    assert cycle_events[-1].data['registers']['R[1] CYCLES'] == len(cycle_events)
    durations = [e.data['duration_s'] for e in cycle_events[1:]]
    assert 5 < np.median(durations) < 15


def test_faults_raise_and_clear_alarms():
    sim, _, events, alarms = run_sim(300, 0.5, seed=5)
    raised, cleared = alarms.count('alarm'), alarms.count('alarm_clear')
    assert raised >= 3
    # every alarm is cleared, except possibly one still waiting for its reset when the run stops
    assert cleared == raised or (cleared == raised - 1 and alarms[-1] == 'alarm')
    assert any(e.type == 'status_change' and e.code == 'alarm' for e in events)


def test_no_faults_when_rate_zero():
    _, _, _, alarms = run_sim(120, 0.0, seed=6)
    assert alarms == []


def test_deriver_does_not_spike_after_gap():
    d = Deriver()
    d.process(Sample(t=0.0, robot_id='t', source='live', q=[0] * 6, tcp=[0] * 6))
    s = Sample(t=5.0, robot_id='t', source='live', q=[90, 0, 0, 0, 0, 0], tcp=[500, 0, 0, 0, 0, 0])
    d.process(s)
    assert s.qd == [0.0] * 6 and s.tcp_speed == 0.0


def test_taught_points_reachable():
    assert all(robot.within_limits(q) for q in P.values())


# --- FANUC file parsers. ASSUMED formats until the real controller files are seen on 2026-12-05. ---------------------
from app.collectors.fanuc_live import ParseError, parse_alarm_lines, parse_curpos  # noqa: E402

ASSUMED_CURPOS = """
 Group #: 1
 Joint Position (deg):
   J1 =   12.345  J2 =  -5.000  J3 =   10.250
   J4 =    0.000  J5 = -90.500  J6 =  180.000
 World Position:
   X =  1055.00  Y =   0.00  Z =  1055.00
   W =   180.00  P = -90.00  R =    0.00
"""


def test_parse_curpos_assumed_format():
    joints, cart = parse_curpos(ASSUMED_CURPOS)
    assert joints == [12.345, -5.0, 10.25, 0.0, -90.5, 180.0]
    assert cart == [1055.0, 0.0, 1055.0, 180.0, -90.0, 0.0]


def test_parse_curpos_refuses_incomplete_data():
    with pytest.raises(ParseError):
        parse_curpos('J1 = 1.0  J2 = 2.0  (rest missing)')


def test_parse_alarm_lines():
    lines = parse_alarm_lines('  1 04-DEC-26 10:42 SRVO-050 Collision Detect alarm (G:1 A:2)\n  noise line\n')
    assert lines[0][0] == 'SRVO-050' and lines[0][1].startswith('Collision Detect')


# --- assistant intent routing (no model needed) ---------------------------------------------------------------------
@pytest.mark.parametrize('question, intent', [
    ('hi', 'greeting'), ('Hello there!', 'greeting'), ('good morning', 'greeting'), ('how are you?', 'how_are_you'),
    ('thanks!', 'thanks'), ('thank you very much', 'thanks'), ('bye', 'bye'), ('what can you do?', 'who'),
    ('Move the robot to home', 'command'), ('please stop the program', 'command'), ('reset the alarm', 'command'),
    ('what is OEE?', 'general'), ('what is the capital of France?', 'general'), ('tell me a joke', 'general'),
    ('what is the OEE of the robot?', 'robot'), ('any alarms today?', 'robot'), ('Which joint works hardest?', 'robot'),
    ('why did it stop?', 'robot'), ('hi, any alarms in the last hour?', 'robot'),
])
def test_assistant_intent(question, intent):
    from app import agent
    assert agent.classify(question) == intent


def test_assistant_smalltalk_and_commands_need_no_model(monkeypatch):
    from app import agent
    monkeypatch.setattr(agent, '_chat', lambda *a, **k: pytest.fail('model must not be called'))
    for q in ('hi', 'thanks', 'what can you do?', 'move the robot to home'):
        r = agent.ask(None, q)
        assert r['answer'] and r['model'] is None and r['facts'] is None


def test_assistant_follow_up_keeps_robot_context():
    from app import agent
    history = [{'q': 'any alarms today?', 'a': '8 alarms: 5 x SIM-001, 3 x SIM-002'}]
    assert agent.classify('which of them happened more often?', history) == 'robot'
    assert agent.classify('which of them happened more often?') == 'general'
    assert agent.classify('what is the capital of Japan?', history) == 'general'


# --- alarm manual parser and plain-language guard -------------------------------------------------------------------
MANUAL_PAGES = [
    'B-83525EN/07 MAINTENANCE 3. TROUBLESHOOTING \n- 60 - \nSRVO-266 FENCE1 status abnormal \nSRVO-267 FENCE2 status abnormal \n'
    '(Explanation) A chain alarm was detected with the EAS (FENCE) signal. \n'
    '(Action 1) Check whether the circuitry connected to the dual input signal (EAS) is \nfaulty. \n \n'
    'Before executing the (Action 2), perform a complete controller back up. \n(Action 2) Replace the main board. \n \n'
    ' WARNING \n If this alarm is issued, do not reset the chain error alarm. \n \nEmergency stop board \n'
    'Fig.3.5 (b) SRVO-266 FENCE1 status abnormal \n',
    'SRVO-084 BZAL alarm (Track enc:i) \n(Explanation) Battery not connected. See the description about the BZAL alarm '
    '(SRVO-062). \n \n       6 SRVO-001 Operator panel E-stop \n',
]


def test_manual_parser_groups_notes_and_noise():
    from app.alarm_manual import parse_pages
    e = parse_pages(MANUAL_PAGES)
    assert set(e) == {'SRVO-266', 'SRVO-267', 'SRVO-084'}            # history-screen lines and figure captions are not entries
    a = e['SRVO-266']
    assert a['title'] == 'FENCE1 status abnormal' and e['SRVO-267']['title'] == 'FENCE2 status abnormal'
    assert a['actions'] == ['Check whether the circuitry connected to the dual input signal (EAS) is faulty.',
                            'Replace the main board.']                 # figure label 'Emergency stop board' not appended
    assert any(n.startswith('Before executing') for n in a['notes']) and any(n.startswith('WARNING:') for n in a['notes'])
    assert a['related'] == ['SRVO-267'] and a['page'] == 1
    assert e['SRVO-084']['see_also'] == ['SRVO-062'] and e['SRVO-084']['actions'] == []


def test_simplified_text_keeps_manual_steps_and_warnings():
    from app.alarms import compose_simple, normalise
    row = {'explanation': 'E', 'actions': ['Do A.', 'Do B.'], 'notes': ['WARNING: do not reset.']}
    ok = compose_simple(row, 'What happened: Short.\nWhat to do:\n1. A\n2. B\nSafety: invented warning')
    assert '1. A' in ok and 'invented' not in ok and 'WARNING: do not reset.' in ok
    dropped = compose_simple(row, 'What happened: Short.\nWhat to do:\n1. A only')    # a step lost -> manual steps
    assert '1. Do A.' in dropped and '2. Do B.' in dropped
    assert compose_simple(row, '') is None
    assert normalise('srvo 62') == 'SRVO-062' and normalise('SRVO-0062') == 'SRVO-062' and normalise('hello') is None


def test_alarm_code_questions_route_to_manual():
    from app import agent
    assert agent.classify('what does SRVO-050 mean?') == 'alarm_code'
    assert agent.classify('srvo 62') == 'alarm_code'
    assert agent.classify('reset SRVO-050') == 'command'


def test_simplified_step_that_changes_meaning_falls_back_to_manual():
    from app.alarms import compose_simple
    row = {'explanation': 'E', 'notes': [], 'actions': ['Replace the teach pendant.', 'Replace the main board.']}
    text = compose_simple(row, 'What happened: x\n1. Replace the teach pendant.\n'
                               '2. Before replacing the main board, back up the controller.')    # SRVO-206, seen live
    assert '2. Replace the main board.' in text and 'back up' not in text


def test_live_alarm_history_raises_and_clears():
    from app.collectors.fanuc_live import alarm_changes
    open_ = set()
    first = '  1 SRVO-001 Operator panel E-stop  05-DEC-26 10:00\n'
    assert alarm_changes(first, None, open_) == [] and not open_            # first read is history only
    seen = {first.strip()}
    text = '  1 SRVO-050 Collision Detect alarm (G:1 A:3) 05-DEC-26 10:05\n' + first
    assert [c[:2] for c in alarm_changes(text, seen, open_)] == [('alarm', 'SRVO-050')] and open_ == {'SRVO-050'}
    seen = {l.strip() for l in text.splitlines()}
    text = '  1 R E S E T 05-DEC-26 10:06\n' + text
    assert [c[:2] for c in alarm_changes(text, seen, open_)] == [('alarm_clear', 'SRVO-050')] and not open_


def test_parse_simple_text():
    from app.alarms import parse_simple
    happened, steps, safety = parse_simple('What happened: Battery empty.\nWhat to do:\n1. Replace battery.\n2. Check cable.\n'
                                           'Safety (from the manual): CAUTION: master again.')
    assert happened == 'Battery empty.' and steps == ['Replace battery.', 'Check cable.'] and safety.startswith('CAUTION')
    assert parse_simple(None) == (None, [], None)
