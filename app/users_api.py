"""Accounts: every user changes their own password; admins list, create and edit users.

Guards: an admin can't demote or switch off themselves, and the last active admin always stays.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import auth
from app.alarms import audit
from app.db import pool

router = APIRouter()
ROLES = sorted(auth.ROLE_PERMISSIONS)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


class NewUser(BaseModel):
    username: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_.@-]+$')
    password: str = Field(min_length=8, max_length=200)
    role: str


class UserChange(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)


def _row(row):
    return {**auth.public_user(row), 'created_at': row['created_at'].isoformat(),
            'last_login_at': row['last_login_at'].isoformat() if row['last_login_at'] else None}


@router.post('/api/auth/password')
def change_own_password(body: PasswordChange, user=Depends(auth.current_user)):
    if not auth.verify_password(body.current_password, user['password_hash']):
        raise HTTPException(400, 'The current password is not correct.')
    with pool.cursor() as cur:
        cur.execute('UPDATE users SET password_hash = %s WHERE id = %s', (auth.hash_password(body.new_password), user['id']))
        audit(user['username'], 'password_changed', user['username'], cur=cur)
    return {'ok': True}


@router.get('/api/users')
def list_users(_admin=Depends(auth.require('users.manage'))):
    with pool.cursor() as cur:
        cur.execute('SELECT * FROM users ORDER BY username')
        return {'roles': ROLES, 'users': [_row(r) for r in cur.fetchall()]}


@router.post('/api/users', status_code=201)
def create_user(body: NewUser, admin=Depends(auth.require('users.manage'))):
    if body.role not in ROLES:
        raise HTTPException(422, f'Role must be one of {", ".join(ROLES)}.')
    with pool.cursor() as cur:
        cur.execute('SELECT 1 FROM users WHERE lower(username) = lower(%s)', (body.username,))
        if cur.fetchone():
            raise HTTPException(409, f'User {body.username} already exists.')
        cur.execute('INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s) RETURNING *',
                    (body.username, auth.hash_password(body.password), body.role))
        row = cur.fetchone()
        audit(admin['username'], 'user_created', body.username, {'role': body.role}, cur=cur)
        return _row(row)


@router.patch('/api/users/{user_id}')
def change_user(user_id: int, body: UserChange, admin=Depends(auth.require('users.manage'))):
    if body.role is not None and body.role not in ROLES:
        raise HTTPException(422, f'Role must be one of {", ".join(ROLES)}.')
    with pool.cursor() as cur:
        cur.execute('SELECT * FROM users WHERE id = %s FOR UPDATE', (user_id,))
        target = cur.fetchone()
        if not target:
            raise HTTPException(404, 'User not found.')
        losing_admin = target['role'] == 'admin' and target['is_active'] and (
            (body.role is not None and body.role != 'admin') or body.is_active is False)
        if losing_admin:
            if target['id'] == admin['id']:
                raise HTTPException(400, 'You cannot remove your own admin rights or switch off your own account.')
            cur.execute("SELECT count(*) AS n FROM users WHERE role = 'admin' AND is_active")
            if cur.fetchone()['n'] <= 1:
                raise HTTPException(400, 'At least one active admin must remain.')
        cur.execute('UPDATE users SET role = coalesce(%s, role), is_active = coalesce(%s, is_active), '
                    'password_hash = coalesce(%s, password_hash) WHERE id = %s RETURNING *',
                    (body.role, body.is_active, auth.hash_password(body.password) if body.password else None, user_id))
        row = cur.fetchone()
        changes = {}
        if body.role is not None and body.role != target['role']:
            changes['role'] = [target['role'], body.role]
        if body.is_active is not None and body.is_active != target['is_active']:
            changes['active'] = [target['is_active'], body.is_active]
        if body.password:
            changes['password'] = 'reset by admin'
        if changes:
            audit(admin['username'], 'user_changed', target['username'], changes, cur=cur)
        return _row(row)
