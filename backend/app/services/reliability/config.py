"""Reliability settings. Read from environment at call time (no change to core/config.py needed)."""
from __future__ import annotations

import os

from app.core.config import get_settings

SERVICES = ("groq", "gemini", "postgres", "slack", "gmail", "quickchart", "ml_api", "n8n")


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    return int(_f(name, default))


def retry_delays() -> tuple[float, ...]:
    raw = os.environ.get("RETRY_DELAYS_S", "")
    try:
        vals = tuple(float(x) for x in raw.split(",") if x.strip())
    except ValueError:
        vals = ()
    return vals or (5.0, 15.0, 30.0, 60.0, 120.0)


def retry_jitter() -> float:
    return _f("RETRY_JITTER", 0.2)


def max_retry_after_s() -> float:
    """A Retry-After above this is not waited for: the caller fails over / dead-letters instead."""
    return _f("RETRY_AFTER_MAX_S", 300.0)


def breaker_failure_threshold() -> int:
    return _i("BREAKER_FAILURE_THRESHOLD", 5)


def breaker_cooldown_s() -> float:
    return _f("BREAKER_COOLDOWN_S", 30.0)


def breaker_half_open_successes() -> int:
    return _i("BREAKER_HALF_OPEN_SUCCESSES", 1)


def error_dedup_window_s() -> int:
    return _i("ERROR_DEDUP_WINDOW_S", 300)


def llm_max_retries() -> int:
    """Retries per provider for LLM calls (interactive path: small, then fail over)."""
    return _i("LLM_MAX_RETRIES", 2)


def llm_max_wait_s() -> float:
    return _f("LLM_MAX_WAIT_S", 20.0)


def gemini_chat_model() -> str:
    return os.environ.get("GEMINI_CHAT_MODEL", "gemini-2.0-flash")


def gemini_base_url() -> str:
    return os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")


def slack_webhook_url() -> str:
    return os.environ.get("SLACK_WEBHOOK_URL", "")


def slack_bot_token() -> str:
    return os.environ.get("SLACK_BOT_TOKEN", "")


def gmail_access_token() -> str:
    return os.environ.get("GMAIL_ACCESS_TOKEN", "")


def gmail_sender() -> str:
    return os.environ.get("GMAIL_SENDER", "me")


def fault_injection_allowed() -> bool:
    s = get_settings()
    return (not s.is_production) or os.environ.get("FAULT_INJECTION_ENABLED", "").lower() in ("1", "true", "yes")
