"""Apply app/db/migrations/NNN_*.sql in order, once each, inside one transaction per file."""
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent / 'migrations'


def migrate(conn):
    """Bring the schema up to date; returns the list of files applied now."""
    applied_now = []
    with conn.cursor() as cur:
        cur.execute('CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())')
        conn.commit()
        cur.execute('SELECT name FROM schema_migrations')
        done = {row[0] for row in cur.fetchall()}
    for path in sorted(MIGRATIONS.glob('[0-9][0-9][0-9]_*.sql')):
        if path.name in done:
            continue
        try:
            with conn.cursor() as cur:
                cur.execute(path.read_text(encoding='utf-8'))
                cur.execute('INSERT INTO schema_migrations (name) VALUES (%s)', (path.name,))
            conn.commit()
            applied_now.append(path.name)
        except Exception:
            conn.rollback()
            raise
    return applied_now
