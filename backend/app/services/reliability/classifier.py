"""Deterministic error classification: exception type, HTTP status, then message patterns -> a fixed code.

The in-code table mirrors the seed of app.error_categories (a test keeps them identical).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

# code -> (retryable, severity, max retries after the first try)
CATEGORIES: dict[str, tuple[bool, str, int]] = {
    "db_connectivity": (True, "critical", 5),
    "sql_syntax": (False, "low", 0),
    "sql_security": (False, "high", 0),
    "api_auth": (False, "high", 0),
    "rate_limit": (True, "medium", 5),
    "timeout": (True, "medium", 3),
    "invalid_ai_output": (True, "medium", 2),
    "missing_data": (False, "medium", 0),
    "duplicate_data": (False, "low", 0),
    "schema_change": (False, "high", 0),
    "ml_inference": (True, "medium", 2),
    "ml_training": (False, "high", 0),
    "webhook": (True, "medium", 5),
    "notification": (True, "medium", 5),
    "permission": (False, "high", 0),
    "workflow": (True, "medium", 3),
    "frontend": (False, "low", 0),
    "backend": (False, "high", 0),
    "unknown": (False, "medium", 0),
}

# Never retried, whatever an exception claims: security, auth, permission, validation, duplicates.
HARD_NO_RETRY = frozenset({"sql_security", "api_auth", "permission", "schema_change", "sql_syntax", "duplicate_data",
                           "missing_data", "ml_training"})

PROVIDERS = ("groq", "gemini")


@dataclass(frozen=True)
class Classification:
    code: str
    retryable: bool
    severity: str
    max_retries: int
    retry_after: float | None = None
    unknown_state: bool = False
    http_status: int | None = None
    reason: str = ""

    def as_dict(self) -> dict:
        return {"code": self.code, "retryable": self.retryable, "severity": self.severity, "max_retries": self.max_retries,
                "retry_after": self.retry_after, "unknown_state": self.unknown_state, "http_status": self.http_status}


def _mk(code: str, *, retryable: bool | None = None, retry_after: float | None = None, status: int | None = None,
        unknown_state: bool = False, reason: str = "") -> Classification:
    r, sev, n = CATEGORIES[code]
    if retryable is None:
        retryable = r
    if code in HARD_NO_RETRY or unknown_state:
        retryable = False
    if not retryable:
        n = 0
    return Classification(code, retryable, sev, n, retry_after, unknown_state, status, reason)


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        import email.utils
        import datetime as dt
        d = email.utils.parsedate_to_datetime(value)
        return max(0.0, (d - dt.datetime.now(d.tzinfo or dt.UTC)).total_seconds())
    except (TypeError, ValueError):
        return None


_MSG: list[tuple[re.Pattern, str]] = [
    (re.compile(r"rate.?limit|too many requests|quota|\b429\b", re.I), "rate_limit"),
    (re.compile(r"timed? ?out|timeout|deadline exceeded", re.I), "timeout"),
    (re.compile(r"connection refused|could not connect|connection (reset|closed)|server closed the connection|"
                r"no route to host|name or service not known|pool.*(timeout|exhaust)|couldn.t get a connection|"
                r"the connection is lost|connection failed", re.I), "db_connectivity"),
    (re.compile(r"syntax error|does not exist|undefined (column|table)|unknown column|invalid input syntax", re.I), "sql_syntax"),
    (re.compile(r"blocked by|not allowed|forbidden|read-?only|only select|personal data|write_request|sql guard", re.I), "sql_security"),
    (re.compile(r"duplicate key|already exists|unique constraint|duplicate (record|batch|row)", re.I), "duplicate_data"),
    (re.compile(r"unauthori[sz]ed|invalid api key|authentication fail|invalid.*token|401", re.I), "api_auth"),
    (re.compile(r"permission denied|role required|forbidden role|insufficient privilege", re.I), "permission"),
    (re.compile(r"not trained|model.*(missing|not found)|artifact.*(missing|not found)|no such file", re.I), "missing_data"),
    (re.compile(r"not valid json|invalid json|json.*(decode|schema)|schema validation", re.I), "invalid_ai_output"),
    (re.compile(r"inference|predict", re.I), "ml_inference"),
    (re.compile(r"training", re.I), "ml_training"),
    (re.compile(r"webhook", re.I), "webhook"),
    (re.compile(r"slack|gmail|e-?mail send|notification", re.I), "notification"),
]


def _from_status(status: int, service: str | None, retry_after: float | None) -> Classification | None:
    ext = service in PROVIDERS or service in ("slack", "gmail", "n8n", "quickchart")
    if status == 429:
        return _mk("rate_limit", retry_after=retry_after, status=status)
    if status == 401:
        return _mk("api_auth", status=status)
    if status == 403:
        return _mk("api_auth" if ext else "permission", status=status)
    if status in (408, 504):
        return _mk("timeout", status=status, retry_after=retry_after)
    if status == 404:
        return _mk("missing_data", status=status)
    if status == 409:
        return _mk("duplicate_data", status=status)
    if status in (400, 413, 422):
        return _mk("schema_change", status=status)
    if status >= 500:
        if service in ("slack", "gmail"):
            return _mk("notification", status=status, retry_after=retry_after)
        if service == "n8n":
            return _mk("webhook", status=status, retry_after=retry_after)
        if service == "postgres":
            return _mk("db_connectivity", status=status)
        if ext:
            return _mk("timeout", status=status, retry_after=retry_after, reason="upstream 5xx")
        return _mk("backend", status=status)
    return None


def classify(exc: BaseException | None = None, *, status: int | None = None, message: str | None = None,
             service: str | None = None) -> Classification:
    """Return the deterministic classification for an exception and/or HTTP status and/or message."""
    # 1. our own controlled types
    cat = getattr(exc, "category", None)
    if cat in CATEGORIES and exc is not None and hasattr(exc, "retry_after"):
        from app.services.reliability.errors import UnknownState
        return _mk(cat, retryable=getattr(exc, "retryable", None), retry_after=getattr(exc, "retry_after", None),
                   status=getattr(exc, "status", None), unknown_state=isinstance(exc, UnknownState), reason=type(exc).__name__)

    retry_after = None
    resp = getattr(exc, "response", None)
    if resp is not None:
        status = status or getattr(resp, "status_code", None)
        retry_after = parse_retry_after(getattr(resp, "headers", {}).get("retry-after"))
    msg = message if message is not None else (str(exc) if exc is not None else "")

    # 2. library exception types
    if exc is not None:
        mod = type(exc).__module__ or ""
        name = type(exc).__name__
        if mod.startswith("psycopg"):
            import psycopg
            from psycopg import errors as pe
            if isinstance(exc, pe.QueryCanceled):
                return _mk("timeout", reason=name)
            if isinstance(exc, pe.InsufficientPrivilege):
                return _mk("permission", reason=name)
            if isinstance(exc, pe.UniqueViolation):
                return _mk("duplicate_data", reason=name)
            if isinstance(exc, (pe.SyntaxError, pe.UndefinedColumn, pe.UndefinedTable, pe.UndefinedFunction, pe.InvalidTextRepresentation)):
                return _mk("sql_syntax", reason=name)
            if isinstance(exc, (pe.NotNullViolation, pe.CheckViolation, pe.ForeignKeyViolation, pe.DatatypeMismatch)):
                return _mk("schema_change", reason=name)
            if isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)) or name in ("PoolTimeout", "PoolClosed", "TooManyRequests"):
                return _mk("db_connectivity", reason=name)
        if mod.startswith("psycopg_pool"):
            return _mk("db_connectivity", reason=name)
        if mod.split(".")[0] == "app" and name == "GuardError":
            return _mk("sql_security", reason=name)
        if mod.startswith("httpx"):
            import httpx
            if isinstance(exc, httpx.HTTPStatusError) and status:
                c = _from_status(status, service, retry_after)
                if c:
                    return c
            if isinstance(exc, httpx.TransportError):      # includes timeouts
                if service == "n8n":
                    return _mk("webhook", reason=name)
                if service in ("slack", "gmail"):
                    return _mk("notification", reason=name)
                if service == "postgres":
                    return _mk("db_connectivity", reason=name)
                if isinstance(exc, httpx.TimeoutException):
                    return _mk("timeout", reason=name)
                return _mk("timeout", reason=name + " (connection)")
        if isinstance(exc, json.JSONDecodeError):
            return _mk("invalid_ai_output", reason=name)
        if isinstance(exc, FileNotFoundError):
            return _mk("missing_data", reason=name)
        if isinstance(exc, UnicodeDecodeError) or name in ("ParserError", "EmptyDataError") or (name == "Error" and "csv" in mod):
            return _mk("schema_change", reason=name)
        if isinstance(exc, TimeoutError):
            return _mk("timeout", reason=name)
        if isinstance(exc, PermissionError):
            return _mk("permission", reason=name)
        if isinstance(exc, (ConnectionError, OSError)) and not isinstance(exc, (FileNotFoundError, PermissionError)):
            return _mk("db_connectivity" if service == "postgres" else "timeout", reason=name)

    # 3. HTTP status
    if status:
        c = _from_status(status, service, retry_after)
        if c:
            return c

    # 4. message patterns
    for pat, code in _MSG:
        if pat.search(msg or ""):
            if code in ("ml_inference", "ml_training") and service not in ("ml_api", None) and service in PROVIDERS:
                continue
            return _mk(code, retry_after=retry_after, status=status, reason="message")

    if service == "ml_api" and exc is not None:
        return _mk("ml_inference", reason="service")
    if exc is not None and isinstance(exc, (ValueError, TypeError, AssertionError)):
        return _mk("schema_change" if isinstance(exc, ValueError) else "backend", reason=type(exc).__name__)
    return _mk("unknown" if exc is None and not msg else "backend" if exc is not None else "unknown", reason="default")
