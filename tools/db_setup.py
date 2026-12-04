"""One-time PostgreSQL setup for ORSM (OMINISIGHT Robotic System Monitoring) (run it yourself in a terminal).

Creates the login role `twin_app` (random password) and the database `ominisight_twin` owned by it,
then writes the connection string to `.env` in the project root. The superuser password is asked for
interactively and is never stored. Tables are created by the app itself (app/db/migrations).

Usage:
    python tools/db_setup.py [--host 127.0.0.1] [--port 5400] [--superuser postgres]

Safe to run again: it keeps an existing database and only resets the twin_app password (and .env).
"""
import argparse
import getpass
import secrets
import sys
from pathlib import Path

import psycopg2
from psycopg2 import sql

ROLE = 'twin_app'
DATABASE = 'ominisight_twin'
ENV_FILE = Path(__file__).resolve().parent.parent / '.env'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=5400)
    parser.add_argument('--superuser', default='postgres')
    args = parser.parse_args()

    admin_password = getpass.getpass(f'Password of PostgreSQL user "{args.superuser}" (not stored): ')
    try:
        conn = psycopg2.connect(host=args.host, port=args.port, user=args.superuser, password=admin_password, dbname='postgres')
    except psycopg2.OperationalError as error:
        print(f'Cannot connect as {args.superuser}: {error}'.strip())
        return 1
    conn.autocommit = True
    app_password = secrets.token_urlsafe(24)
    with conn.cursor() as cur:
        cur.execute('SELECT 1 FROM pg_roles WHERE rolname = %s', (ROLE,))
        verb = 'ALTER' if cur.fetchone() else 'CREATE'
        cur.execute(sql.SQL(verb + ' ROLE {} WITH LOGIN PASSWORD %s').format(sql.Identifier(ROLE)), (app_password,))
        print(f'Role {ROLE}: {verb.lower()}d')
        cur.execute('SELECT 1 FROM pg_database WHERE datname = %s', (DATABASE,))
        if cur.fetchone():
            print(f'Database {DATABASE}: exists, kept')
        else:
            cur.execute(sql.SQL('CREATE DATABASE {} OWNER {} ENCODING %s').format(sql.Identifier(DATABASE), sql.Identifier(ROLE)), ('UTF8',))
            print(f'Database {DATABASE}: created')
        cur.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(DATABASE)))
        cur.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(DATABASE), sql.Identifier(ROLE)))
    conn.close()

    lines = [line for line in (ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []) if not line.startswith('TWIN_DB_DSN=')]
    lines.append(f'TWIN_DB_DSN=postgresql://{ROLE}:{app_password}@{args.host}:{args.port}/{DATABASE}')
    ENV_FILE.write_text('\n'.join(lines) + '\n')
    print(f'Connection string written to {ENV_FILE} (keep this file private; do not copy it to customers).')

    # Prove the new login works.
    check = psycopg2.connect(host=args.host, port=args.port, user=ROLE, password=app_password, dbname=DATABASE)
    with check.cursor() as cur:
        cur.execute('SELECT current_user, current_database(), version()')
        user, database, version = cur.fetchone()
    check.close()
    print(f'OK: connected as {user} to {database} ({version.split(",")[0]})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
