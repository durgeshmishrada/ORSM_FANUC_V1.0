/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import api from '../lib/axios';

/** The signed-in user as the backend reports it (/auth/me): role + the permissions that role grants. */
export interface SessionUser {
  id: number;
  username: string;
  role: string;
  is_active: boolean;
  permissions: string[];
}

interface SessionValue {
  user: SessionUser | null;
  loading: boolean;
  signIn: (username: string, password: string) => Promise<{ ok: true } | { ok: false; error: string }>;
  signOut: () => void;
  replaceToken: (token: string) => void;      // after a password change
  can: (permission: string) => boolean;
}

const TOKEN_KEY = 'access_token';
const SessionContext = createContext<SessionValue | null>(null);

function readToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function getAccessToken(): string | null {
  return readToken();
}

export function SessionProvider({ children, onSignOut }: { children: React.ReactNode; onSignOut?: () => void }) {
  const [user, setUser] = useState<SessionUser | null>(null);
  const [loading, setLoading] = useState<boolean>(() => Boolean(readToken()));

  useEffect(() => {
    if (!readToken()) return;
    api.get<SessionUser>('/auth/me')
      .then((res) => setUser(res.data))
      .catch(() => {
        try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const signIn = useCallback(async (username: string, password: string) => {
    try {
      const form = new URLSearchParams();
      form.set('username', username);
      form.set('password', password);
      const token = await api.post<{ access_token: string }>('/auth/token', form, {
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      });
      window.localStorage.setItem(TOKEN_KEY, token.data.access_token);
      const me = await api.get<SessionUser>('/auth/me');
      setUser(me.data);
      return { ok: true as const };
    } catch (err: unknown) {
      try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
      setUser(null);
      const detail = axios.isAxiosError<{ detail?: unknown }>(err) ? err.response?.data?.detail : undefined;
      const status = axios.isAxiosError(err) ? err.response?.status : undefined;
      const error = typeof detail === 'string'
        ? detail
        : status === undefined
          ? 'The OMINISIGHT server is not reachable. Check that it is running.'
          : 'Sign-in failed. Check your username and password.';
      return { ok: false as const, error };
    }
  }, []);

  const signOut = useCallback(() => {
    try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
    setUser(null);
    onSignOut?.();
  }, [onSignOut]);

  const replaceToken = useCallback((token: string) => {
    try { window.localStorage.setItem(TOKEN_KEY, token); } catch { /* storage blocked: signed out on the next call */ }
  }, []);

  const can = useCallback((permission: string) => Boolean(user?.permissions.includes(permission)), [user]);

  const value = useMemo(() => ({ user, loading, signIn, signOut, replaceToken, can }), [user, loading, signIn, signOut, replaceToken, can]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error('useSession must be used inside SessionProvider');
  return value;
}
