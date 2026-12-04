"""Create or reset a user of the twin app (run it yourself; the password is typed, never stored in plain text).

Usage:
    python tools/create_user.py <username> [--role admin|engineer|operator|viewer]

Roles: admin (everything + users), engineer (connect robot, MES, assistant), operator (view live, MES, assistant),
viewer (view live and MES). Running it again for an existing user resets the password and role.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.auth import ROLE_PERMISSIONS, hash_password  # noqa: E402
from app.db import pool  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('username')
    parser.add_argument('--role', default='admin', choices=sorted(ROLE_PERMISSIONS))
    parser.add_argument('--password-stdin', action='store_true', help='read the password from standard input (scripts)')
    args = parser.parse_args()
    username = args.username.strip()
    if not username or len(username) > 64:
        print('Username must be 1-64 characters.')
        return 1
    if args.password_stdin:
        password = sys.stdin.readline().rstrip('\r\n')
    else:
        password = getpass.getpass(f'Password for {username}: ')
        if getpass.getpass('Repeat password: ') != password:
            print('Passwords differ.')
            return 1
    if len(password) < 8:
        print('Use at least 8 characters.')
        return 1
    try:
        with pool.cursor() as cur:
            cur.execute('INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) '
                        'ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, '
                        'role = EXCLUDED.role, is_active = true RETURNING (xmax = 0) AS created',
                        (username, hash_password(password), args.role))
            created = cur.fetchone()['created']
    except pool.DatabaseUnavailable as error:
        print(f'Database not reachable: {error}')
        return 1
    print(f"User {username} ({args.role}) {'created' if created else 'updated'}.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
