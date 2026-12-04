"""Shared PostgreSQL connections for API requests (the writer has its own connection)."""
import contextlib
import threading

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

from app.config import settings
from app.db.migrate import migrate


class DatabaseUnavailable(Exception):
    pass


_pool = None
_lock = threading.Lock()


def init():
    """Create the pool and apply migrations. Raises DatabaseUnavailable when PostgreSQL can't be reached."""
    global _pool
    if not settings.db_dsn:
        raise DatabaseUnavailable('TWIN_DB_DSN not set: run python tools/db_setup.py')
    with _lock:
        if _pool is None:
            try:
                conn = psycopg2.connect(settings.db_dsn, connect_timeout=3)
                try:
                    migrate(conn)
                finally:
                    conn.close()
                _pool = ThreadedConnectionPool(1, 8, settings.db_dsn, connect_timeout=3, application_name='ominisight-twin-api')
            except psycopg2.Error as error:
                raise DatabaseUnavailable(f'database not reachable: {str(error).strip()[:200]}') from error


@contextlib.contextmanager
def cursor():
    """Dict cursor in a transaction; commits on success."""
    if _pool is None:
        init()
    try:
        conn = _pool.getconn()
    except psycopg2.Error as error:
        raise DatabaseUnavailable(str(error).strip()[:200]) from error
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except psycopg2.OperationalError as error:
        conn.rollback()
        _pool.putconn(conn, close=True)
        conn = None
        raise DatabaseUnavailable(str(error).strip()[:200]) from error
    except Exception:
        conn.rollback()
        raise
    finally:
        if conn is not None:
            _pool.putconn(conn)


def close():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.closeall()
            _pool = None
