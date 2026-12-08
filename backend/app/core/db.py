"""Connection pools. Two roles, two pools:

app_pool       insightflow_app       app tables, dashboards, ML reads
readonly_pool  insightflow_readonly  agent SQL only (read-only, analytics schema only)
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings

_pools: dict[str, ConnectionPool] = {}


def _make_pool(name: str, url: str, max_size: int) -> ConnectionPool:
    pool = ConnectionPool(url, min_size=1, max_size=max_size, open=False, name=name, timeout=15,
                          kwargs={"autocommit": True, "connect_timeout": 10, "prepare_threshold": None})
    pool.open(wait=False)
    return pool


def init_pools() -> None:
    s = get_settings()
    if not s.database_url or not s.readonly_database_url:
        raise RuntimeError("DATABASE_URL and READONLY_DATABASE_URL must both be set")
    _pools["app"] = _make_pool("app", s.database_url, 8)
    _pools["readonly"] = _make_pool("readonly", s.readonly_database_url, 4)


def close_pools() -> None:
    for p in _pools.values():
        p.close(timeout=1)
    _pools.clear()


@contextmanager
def app_conn() -> Iterator[Connection]:
    with _pools["app"].connection() as conn:
        yield conn


@contextmanager
def readonly_conn() -> Iterator[Connection]:
    with _pools["readonly"].connection() as conn:
        yield conn


def fetch_all(query: str, params: Any = None) -> list[dict]:
    with app_conn() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchall()


def fetch_one(query: str, params: Any = None) -> dict | None:
    with app_conn() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchone()


def execute(query: str, params: Any = None) -> int:
    with app_conn() as conn, conn.cursor() as cur:
        cur.execute(query, params)
        return cur.rowcount
