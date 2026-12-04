"""Load the alarm entries of a FANUC maintenance manual (PDF) into the alarm_codes table. Repeatable (upsert).

    python tools/import_alarm_manual.py "Fanuc Robot Series R-30iB Mate + Mate Plus Maintenance Manual.pdf"
    python tools/import_alarm_manual.py <pdf> --simplify      # also write the plain-language versions (local model)

Rows corrected by an admin (origin = 'admin') are not overwritten. A row whose manual text changed loses its cached
plain-language version, so it is written again from the new text.
"""
import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from app import alarms  # noqa: E402
from app.alarm_manual import parse_pages, read_pdf  # noqa: E402
from app.db import pool  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('pdf')
    parser.add_argument('--simplify', action='store_true', help='write plain-language versions with the local model')
    args = parser.parse_args()
    pages = read_pdf(args.pdf)
    entries = parse_pages(pages)
    pool.init()
    new = changed = kept = 0
    with pool.cursor() as cur:
        for row in entries.values():
            cur.execute('SELECT origin, title, explanation, actions, notes FROM alarm_codes WHERE code = %s', (row['code'],))
            old = cur.fetchone()
            if old and old['origin'] == 'admin':
                kept += 1
                continue
            same = old and (old['title'], old['explanation'], old['actions'], old['notes']) == \
                (row['title'], row['explanation'], row['actions'], row['notes'])
            cur.execute("""
                INSERT INTO alarm_codes (code, facility, number, title, explanation, actions, notes, see_also, related,
                                         document, page, updated_by)
                VALUES (%(code)s, %(facility)s, %(number)s, %(title)s, %(explanation)s, %(actions)s, %(notes)s,
                        %(see_also)s, %(related)s, %(document)s, %(page)s, 'import')
                ON CONFLICT (code) DO UPDATE SET title = EXCLUDED.title, explanation = EXCLUDED.explanation,
                    actions = EXCLUDED.actions, notes = EXCLUDED.notes, see_also = EXCLUDED.see_also,
                    related = EXCLUDED.related, document = EXCLUDED.document, page = EXCLUDED.page,
                    updated_at = now(), updated_by = 'import',
                    simple_text = CASE WHEN %(same)s THEN alarm_codes.simple_text END,
                    simple_model = CASE WHEN %(same)s THEN alarm_codes.simple_model END,
                    simple_at = CASE WHEN %(same)s THEN alarm_codes.simple_at END""",
                        {**row, 'actions': json.dumps(row['actions']), 'notes': json.dumps(row['notes']), 'same': bool(same)})
            new += old is None
            changed += bool(old) and not same
        cur.execute("INSERT INTO audit_log (actor, action, target, detail) VALUES ('import', 'alarm_manual_imported', %s, %s)",
                    (pathlib.Path(args.pdf).name, json.dumps({'codes': len(entries), 'new': new, 'changed': changed,
                                                              'kept_admin': kept, 'pages': len(pages)})))
    print(f'{len(pages)} pages, {len(entries)} alarm codes read: {new} new, {changed} changed, '
          f'{len(entries) - new - changed - kept} unchanged, {kept} kept (corrected by an admin).')
    no_action = sorted(c for c, r in entries.items() if not r['actions'])
    if no_action:
        print('Without own actions in the manual (they refer to another code):', ', '.join(no_action))
    if args.simplify:
        t0 = time.time()
        done = alarms.simplify_missing(progress=lambda code: print('  simplified', code, flush=True))
        print(f'{done} plain-language versions written in {time.time() - t0:.0f} s.')


if __name__ == '__main__':
    main()
