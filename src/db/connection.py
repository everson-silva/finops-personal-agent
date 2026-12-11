from contextlib import contextmanager
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool
from config import DATABASE_URL

_pool: ConnectionPool | None = None


def _configure_conn(conn):
  conn.autocommit = True
  register_vector(conn)


def get_pool() -> ConnectionPool:
  global _pool
  if _pool is None:
    _pool = ConnectionPool(
        conninfo=DATABASE_URL,
        min_size=1,
        max_size=5,
        configure=_configure_conn,
    )
  return _pool


@contextmanager
def get_conn():
  with get_pool().connection() as conn:
    yield conn
