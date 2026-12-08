"""Redaction of secrets and PII. Everything stored in error_events / DLQ / logs goes through here."""
from __future__ import annotations

import re
from typing import Any

MASK = "[REDACTED]"

_SENSITIVE_KEY = re.compile(r"(pass(word|wd)?|secret|token|api[-_]?key|authorization|auth|credential|cookie|"
                            r"private[-_]?key|dsn|connection[-_]?string|database[-_]?url|jwt|bearer|x-api-key)", re.I)
_PII_KEY = re.compile(r"^(e-?mail|email_address|phone|phone_number|mobile|telephone|full_name|home_address)$", re.I)

_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@]+@[^\s/]+[^\s]*", re.I), "[REDACTED-URL]"),   # scheme://user:pass@host
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"), "Bearer " + MASK),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*"), MASK),               # JWT
    (re.compile(r"\bgsk_[A-Za-z0-9]{8,}"), MASK),                                                      # Groq
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), MASK),                                                  # Google API key
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{8,}"), MASK),                                             # Slack tokens
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"), MASK),
    (re.compile(r"\bya29\.[A-Za-z0-9_\-]{10,}"), MASK),                                                # Google OAuth access token
    (re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+"), "[REDACTED-WEBHOOK]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[-_]?key|apikey|authorization|x-api-key)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&\"']+)"),
     lambda m: f"{m.group(1)}{m.group(2)}{MASK}"),                                                     # key=value
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[REDACTED-EMAIL]"),
]
_PHONE = re.compile(r"(?<![\w.])\+?\d[\d ()\-]{7,}\d(?![\w])")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _phone_sub(m: re.Match) -> str:
    t = m.group(0)
    if _ISO_DATE.match(t) or sum(c.isdigit() for c in t) < 9:
        return t
    return "[REDACTED-PHONE]"


def redact_text(s: str | None, max_len: int = 2000) -> str:
    if not s:
        return ""
    out = str(s)[:max_len]          # slice first: the regexes never see more than max_len characters
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    out = _PHONE.sub(_phone_sub, out)
    return out[:max_len]


def redact_obj(o: Any, depth: int = 0) -> Any:
    """Recursively redact dict/list/str. Sensitive keys lose their value entirely."""
    if depth > 8:
        return MASK
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            ks = str(k)
            if _SENSITIVE_KEY.search(ks) or _PII_KEY.match(ks):
                out[ks] = MASK
            else:
                out[ks] = redact_obj(v, depth + 1)
        return out
    if isinstance(o, (list, tuple, set)):
        return [redact_obj(v, depth + 1) for v in list(o)[:200]]
    if isinstance(o, str):
        return redact_text(o, 4000)
    if isinstance(o, (int, float, bool)) or o is None:
        return o
    return redact_text(repr(o), 500)


def contains_secret(s: str) -> bool:
    """True if redact_text would change the text (used by tests and log filters)."""
    return redact_text(s, max_len=10**9) != s
