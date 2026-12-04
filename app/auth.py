"""Sign-in: password hashing, signed access tokens, roles and permissions. Standard library only.

API shape follows the OMINISIGHT MES (POST /api/auth/token form → {access_token}; GET /api/auth/me) so the copied
front-end session code works unchanged.
"""
import base64
import os
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, HTTPException, Request, status

from app.config import ROOT
from app.db import pool

ITERATIONS = 240_000
TOKEN_HOURS = 12

ROLE_PERMISSIONS = {
    'admin': {'live.read', 'robot.connect', 'mes.read', 'ai.ask', 'users.manage', 'audit.read', 'alarms.edit'},
    'engineer': {'live.read', 'robot.connect', 'mes.read', 'ai.ask', 'audit.read'},
    'operator': {'live.read', 'mes.read', 'ai.ask', 'audit.read'},
    'viewer': {'live.read', 'mes.read'},
}


# --- passwords -------------------------------------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), ITERATIONS).hex()
    return f'pbkdf2_sha256${ITERATIONS}${salt}${digest}'


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split('$')
    except ValueError:
        return False
    if algorithm != 'pbkdf2_sha256':
        return False
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), int(iterations)).hex()
    return hmac.compare_digest(candidate, digest)


# --- token signing key (generated once, kept in the git-ignored .env) -------------------------------------------------
def _secret() -> bytes:
    value = os.environ.get('TWIN_SECRET')
    if not value:
        value = secrets.token_urlsafe(48)
        env = ROOT / '.env'
        with env.open('a', encoding='utf-8') as handle:
            handle.write(f'TWIN_SECRET={value}\n')
        os.environ['TWIN_SECRET'] = value
    return value.encode()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def make_token(username: str, role: str) -> str:
    payload = _b64(json.dumps({'sub': username, 'role': role, 'exp': int(time.time()) + TOKEN_HOURS * 3600}).encode())
    signature = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f'{payload}.{signature}'


def read_token(token: str):
    """Payload dict of a valid, unexpired token, else None."""
    try:
        payload, signature = token.split('.')
    except (ValueError, AttributeError):
        return None
    expected = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        data = json.loads(_unb64(payload))
    except ValueError:
        return None
    return data if data.get('exp', 0) > time.time() else None


# --- users -----------------------------------------------------------------------------------------------------------
def public_user(row):
    return {'id': row['id'], 'username': row['username'], 'role': row['role'], 'is_active': row['is_active'],
            'permissions': sorted(ROLE_PERMISSIONS.get(row['role'], set()))}


def authenticate(username: str, password: str):
    with pool.cursor() as cur:
        cur.execute('SELECT * FROM users WHERE username = %s', (username,))
        row = cur.fetchone()
        if not row or not row['is_active'] or not verify_password(password, row['password_hash']):
            return None
        cur.execute('UPDATE users SET last_login_at = now() WHERE id = %s', (row['id'],))
    return row


def user_from_token(token: str):
    data = read_token(token or '')
    if not data:
        return None
    with pool.cursor() as cur:
        cur.execute('SELECT * FROM users WHERE username = %s', (data['sub'],))
        row = cur.fetchone()
    return row if row and row['is_active'] else None


def current_user(request: Request):
    header = request.headers.get('authorization', '')
    token = header[7:] if header.lower().startswith('bearer ') else ''
    try:
        row = user_from_token(token)
    except pool.DatabaseUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f'Database not reachable: {error}') from error
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Not signed in or session expired.',
                            headers={'WWW-Authenticate': 'Bearer'})
    return row


def require(permission: str):
    def dependency(user=Depends(current_user)):
        if permission not in ROLE_PERMISSIONS.get(user['role'], set()):
            raise HTTPException(status.HTTP_403_FORBIDDEN, 'Your role does not allow this.')
        return user
    return dependency

