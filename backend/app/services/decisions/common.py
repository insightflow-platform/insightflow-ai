"""Shared helpers for the decision layer."""
from __future__ import annotations

import datetime as dt
from typing import Any

from app.services import kpis
from app.services.query_runner import to_jsonable

SIMULATION_NOTE = ("Simulated: the intervention was not really carried out; the outcome window is real historical data.")


class DecisionError(Exception):
    """Business-rule failure with an HTTP status; the router turns it into a clean JSON error (no stack trace)."""

    def __init__(self, status: int, message: str, code: str | None = None, extra: dict | None = None):
        super().__init__(message)
        self.status, self.message, self.code, self.extra = status, message, code, extra or {}


def jr(rows: list[dict]) -> list[dict]:
    return [{k: to_jsonable(v) for k, v in r.items()} for r in rows]


def jo(row: dict | None) -> dict | None:
    return None if row is None else {k: to_jsonable(v) for k, v in row.items()}


def f(v: Any) -> float | None:
    return None if v is None else float(v)


def last_day() -> dt.date:
    """Last complete data day (the data's 'today' for windows)."""
    return kpis.data_bounds()["last_complete"]


def data_end() -> dt.date:
    return kpis.data_bounds()["last"]


def pct(cur: float, prev: float) -> float | None:
    return None if not prev else round((cur - prev) / prev * 100, 2)
