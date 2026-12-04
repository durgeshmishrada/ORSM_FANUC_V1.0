"""Read the alarm entries of a FANUC maintenance manual (PDF text layer) into rows for the alarm_codes table.

Entry layout in the manual (B-83525EN, chapter 3 "Troubleshooting"):
    SRVO-266 FENCE1 status abnormal          <- several codes can share one entry
    SRVO-267 FENCE2 status abnormal
    (Explanation) A chain alarm was detected ...
    (Action 1) Check whether ...
    Before executing the (Action 3), perform a complete controller back up ...   <- kept as a note
    (Action 3) Replace the main board.
     WARNING                                                                     <- kept as a note
     If this alarm is issued, do not reset ...
Page headers and figure labels/captions are dropped. Nothing is invented: what the manual does not say stays empty.
"""
import re

CODE_LINE = re.compile(r'^\s*([A-Z]{3,4}-\d{3,4})\s+(.+?)\s*$')
SECTION = re.compile(r'^\s*\((Explanation|Cause|Action\s*\d*|Remedy)\)\s*(.*)$', re.I)
NOTE_HEAD = re.compile(r'^\s*(WARNING|CAUTION|NOTE)\s*$')
BEFORE = re.compile(r'^\s*Before executing', re.I)
PAGE_NOISE = re.compile(r'^\s*(B-\d{5}EN/\d+.*|-\s*\d+\s*-|\d+\.\s*TROUBLESHOOTING.*|MAINTENANCE\b.*|Fig\.\s*\d.*|'
                        r'Table\s+\d.*)\s*$')
REFERENCE = re.compile(r'\b([A-Z]{3,4})\s?-\s?(\d{3,4})\b')
DOCUMENT = 'FANUC R-30iB Mate/Mate Plus Maintenance Manual B-83525EN'


def _clean(text):
    text = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'\b([A-Z]) ([a-z]{3,})', lambda m: m.group(1) + m.group(2) if m.group(1) not in 'AI' else m.group(0), text)


def _next_meaningful(lines, i):
    return next((l for l in lines[i + 1:i + 5] if l.strip() and not PAGE_NOISE.match(l)), '')


def parse_pages(pages, document=DOCUMENT):
    """pages: page texts (index 0 = PDF page 1). Returns {code: row}. A code described twice keeps the first entry
    and gains the extra actions of the second."""
    entries = {}
    state = {'entry': None, 'section': None, 'open': False, 'group': []}

    def close():
        e = state['entry']
        if not e or not (e['explanation'] or e['actions']):
            return
        text = ' '.join([e['explanation'], *e['notes']])
        own = {c for c, _ in e['codes']}
        e['see_also'] = sorted({f'{a}-{b}' for a, b in REFERENCE.findall(text)} - own)
        for code, title in e['codes']:
            row = entries.get(code)
            if row is None:
                entries[code] = {'code': code, 'facility': code.split('-')[0], 'number': int(code.split('-')[1]),
                                 'title': title, 'explanation': e['explanation'], 'actions': list(e['actions']),
                                 'notes': list(e['notes']), 'see_also': e['see_also'],
                                 'related': sorted(own - {code}), 'document': document, 'page': e['page']}
            else:
                row['actions'] += [a for a in e['actions'] if a not in row['actions']]
                row['notes'] += [n for n in e['notes'] if n not in row['notes']]

    for page_no, text in enumerate(pages, start=1):
        lines = (text or '').split('\n')
        for i, line in enumerate(lines):
            if PAGE_NOISE.match(line):
                continue
            code = CODE_LINE.match(line)
            if code:
                nxt = _next_meaningful(lines, i)
                if CODE_LINE.match(nxt) and not state['open']:   # first of a group of codes sharing one entry
                    state['group'].append((code.group(1), _clean(code.group(2))))
                    continue
                if SECTION.match(nxt):
                    close()
                    codes = [*state['group'], (code.group(1), _clean(code.group(2)))]
                    state.update(entry={'codes': codes, 'explanation': '', 'actions': [], 'notes': [], 'page': page_no},
                                 section=None, open=False, group=[])
                    continue
            state['group'] = [] if not code else state['group']
            e = state['entry']
            if e is None:
                continue
            sec = SECTION.match(line)
            if sec:
                kind = sec.group(1).lower()
                state['section'] = 'explanation' if kind in ('explanation', 'cause') else 'action'
                body = _clean(sec.group(2))
                if state['section'] == 'explanation':
                    e['explanation'] = _clean(e['explanation'] + ' ' + body)
                else:
                    e['actions'].append(body)
                state['open'] = True
                continue
            if NOTE_HEAD.match(line) or BEFORE.match(line):
                e['notes'].append(_clean(line) if BEFORE.match(line) else NOTE_HEAD.match(line).group(1) + ':')
                state.update(section='note', open=True)
                continue
            if not line.strip():                 # a blank line ends the running paragraph (figure labels follow)
                state['open'] = False
                continue
            if state['open'] and state['section']:
                if state['section'] == 'explanation':
                    e['explanation'] = _clean(e['explanation'] + ' ' + line)
                elif state['section'] == 'action' and e['actions']:
                    e['actions'][-1] = _clean(e['actions'][-1] + ' ' + line)
                elif state['section'] == 'note' and e['notes']:
                    e['notes'][-1] = _clean(e['notes'][-1] + ' ' + line)
    close()
    for row in entries.values():
        row['actions'] = [a for a in row['actions'] if a]
        row['notes'] = [n for n in row['notes'] if n and not n.endswith(':')]
    return entries


def read_pdf(path):
    from pypdf import PdfReader
    return [page.extract_text() or '' for page in PdfReader(path).pages]
