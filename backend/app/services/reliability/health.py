"""Real service health. Postgres: SELECT 1. Groq / Gemini / Slack / Gmail / n8n: `unconfigured` (gray) when there is no
credential, otherwise one cheap authenticated GET guarded by the circuit breaker. QuickChart needs no credential, so it
is probed directly. ML: model artifacts on disk. Nothing is ever reported healthy without a check that succeeded."""
from __future__ import annotations

import time
from typing import Callable

import httpx

from app.core import db
from app.core.config import get_settings
from app.services.reliability import config as rcfg
from app.services.reliability.circuit import get_breaker
from app.services.reliability.clock import get_clock
from app.services.reliability.http import client
from app.services.reliability.redact import redact_text
from app.services.reliability.store import save_health

_cache: dict = {"at": 0.0, "data": None}


def _result(service: str, status: str, latency_ms: int | None = None, detail: str = "", configured: bool = True) -> dict:
    return {"service": service, "status": status, "latency_ms": latency_ms, "detail": detail, "configured": configured,
            "circuit": get_breaker(service).state}


def _guarded_get(service: str, url: str, headers: dict | None = None, ok_json: Callable[[dict], bool] | None = None) -> dict:
    br = get_breaker(service)
    if not br.allow():
        return _result(service, "down", None, "circuit OPEN: calls suspended until the cool-down ends")
    t0 = time.perf_counter()
    try:
        r = client(8).get(url, headers=headers or {})
    except httpx.HTTPError as exc:
        br.record_failure(type(exc).__name__)
        return _result(service, "down", None, f"{type(exc).__name__}: {redact_text(str(exc), 150)}")
    ms = int((time.perf_counter() - t0) * 1000)
    if r.status_code in (401, 403):
        br.record_success()                    # reachable; the credential is wrong: a config problem, not an outage
        return _result(service, "down", ms, f"authentication rejected (HTTP {r.status_code})")
    if r.status_code == 429:
        br.record_failure("rate limited")
        return _result(service, "degraded", ms, "rate limited (HTTP 429)")
    if r.status_code >= 500:
        br.record_failure(f"HTTP {r.status_code}")
        return _result(service, "down", ms, f"upstream error (HTTP {r.status_code})")
    if r.status_code >= 400:
        br.record_failure(f"HTTP {r.status_code}")
        return _result(service, "degraded", ms, f"unexpected HTTP {r.status_code}")
    if ok_json is not None:
        try:
            if not ok_json(r.json()):
                br.record_failure("provider reported not ok")
                return _result(service, "degraded", ms, "provider answered but reported an error")
        except ValueError:
            br.record_failure("non-JSON answer")
            return _result(service, "degraded", ms, "non-JSON answer")
    br.record_success()
    return _result(service, "healthy", ms, "ok")


def check_postgres() -> dict:
    t0 = time.perf_counter()
    try:
        db.fetch_one("SELECT 1 AS ok")
    except Exception as exc:  # noqa: BLE001
        return _result("postgres", "down", None, f"{type(exc).__name__}: {redact_text(str(exc).splitlines()[0] if str(exc) else '', 150)}")
    return _result("postgres", "healthy", int((time.perf_counter() - t0) * 1000), "SELECT 1 ok")


def check_groq() -> dict:
    s = get_settings()
    if not s.groq_api_key:
        return _result("groq", "unconfigured", detail="GROQ_API_KEY not set", configured=False)
    return _guarded_get("groq", f"{s.groq_base_url}/models", {"Authorization": f"Bearer {s.groq_api_key}"})


def check_gemini() -> dict:
    s = get_settings()
    if not s.gemini_api_key:
        return _result("gemini", "unconfigured", detail="GEMINI_API_KEY not set", configured=False)
    return _guarded_get("gemini", f"{rcfg.gemini_base_url()}/models", {"Authorization": f"Bearer {s.gemini_api_key}"})


def check_slack() -> dict:
    tok = rcfg.slack_bot_token()
    if not tok:
        note = "SLACK_BOT_TOKEN not set" + ("; a webhook URL alone cannot be probed without posting a message" if rcfg.slack_webhook_url() else "")
        return _result("slack", "unconfigured", detail=note, configured=False)
    return _guarded_get("slack", "https://slack.com/api/auth.test", {"Authorization": f"Bearer {tok}"}, lambda j: bool(j.get("ok")))


def check_gmail() -> dict:
    tok = rcfg.gmail_access_token()
    if not tok:
        return _result("gmail", "unconfigured", detail="GMAIL_ACCESS_TOKEN not set", configured=False)
    return _guarded_get("gmail", "https://gmail.googleapis.com/gmail/v1/users/me/profile", {"Authorization": f"Bearer {tok}"})


def check_quickchart() -> dict:
    return _guarded_get("quickchart", f"{get_settings().quickchart_base_url.rstrip('/')}/healthcheck", None)


def check_n8n() -> dict:
    s = get_settings()
    if not (s.n8n_api_url and s.n8n_api_key):
        return _result("n8n", "unconfigured", detail="N8N_API_URL / N8N_API_KEY not set", configured=False)
    return _guarded_get("n8n", f"{s.n8n_api_url.rstrip('/')}/api/v1/workflows?limit=1", {"X-N8N-API-KEY": s.n8n_api_key})


def check_ml_api() -> dict:
    try:
        from app.ml import artifacts
        names = ("forecast_revenue", "forecast_units", "churn")
        have = [n for n in names if artifacts.load_meta(n)]
    except Exception as exc:  # noqa: BLE001
        return _result("ml_api", "down", None, f"{type(exc).__name__}: {redact_text(str(exc), 150)}")
    if len(have) == len(names):
        return _result("ml_api", "healthy", None, "all model artifacts present")
    if not have:
        return _result("ml_api", "down", None, "no model artifacts found")
    return _result("ml_api", "degraded", None, f"missing artifacts: {', '.join(n for n in names if n not in have)}")


CHECKS: dict[str, Callable[[], dict]] = {
    "postgres": check_postgres, "groq": check_groq, "gemini": check_gemini, "slack": check_slack, "gmail": check_gmail,
    "quickchart": check_quickchart, "ml_api": check_ml_api, "n8n": check_n8n,
}


def check_all(refresh: bool = False, max_age_s: float = 15.0) -> list[dict]:
    now = time.monotonic()
    if not refresh and _cache["data"] is not None and now - _cache["at"] < max_age_s:
        return _cache["data"]
    out = []
    for name in rcfg.SERVICES:
        r = CHECKS[name]()
        r["circuit"] = get_breaker(name).state
        out.append(r)
        if r["status"] != "unconfigured":            # an unconfigured service has no availability to measure
            save_health(name, r["status"], r["latency_ms"], r["detail"])
    _cache.update(at=now, data=out)
    return out


def clear_cache() -> None:
    _cache.update(at=0.0, data=None)
