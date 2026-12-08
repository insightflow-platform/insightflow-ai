"""LLM access with failover: Groq (primary, model then fallback model) -> Gemini (OpenAI-compatible endpoint).

Every provider sits behind a circuit breaker and a retry policy (429 honours Retry-After; auth and validation failures are
never retried but still fail over). The message that is returned carries `_model` (as before), `_provider` and `_failover`.
When no key is configured the behaviour is exactly the v1 behaviour: available() is False and chat() raises LLMUnavailable.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import get_settings
from app.services.reliability import config as rcfg
from app.services.reliability import errors as rel_errors
from app.services.reliability import http as rhttp
from app.services.reliability import store
from app.services.reliability.circuit import get_breaker
from app.services.reliability.errors import InvalidAIOutput  # noqa: F401  (re-exported)
from app.services.reliability.jsonval import parse_json_text, validate
from app.services.reliability.redact import redact_text
from app.services.reliability.retry import RetryPolicy, execute


class LLMUnavailable(RuntimeError):
    pass


class ServiceUnavailable(LLMUnavailable, rel_errors.ServiceUnavailable):
    """Controlled failure: every configured provider failed or is circuit-open. The message is safe to show users."""

    def __init__(self, message: str, *, causes: dict | None = None):
        RuntimeError.__init__(self, message)
        self.retry_after = None
        self.status = None
        self.causes = causes or {}


class _ModelRejected(rel_errors.ReliabilityError):
    category = "schema_change"
    retryable = False


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    models: tuple[str, ...]


def providers() -> list[Provider]:
    s = get_settings()
    out: list[Provider] = []
    if s.groq_api_key:
        out.append(Provider("groq", s.groq_base_url, s.groq_api_key, tuple(m for m in (s.groq_model, s.groq_fallback_model) if m)))
    if s.gemini_api_key:
        out.append(Provider("gemini", rcfg.gemini_base_url(), s.gemini_api_key, (rcfg.gemini_chat_model(),)))
    return out


def available() -> bool:
    return bool(providers())


def chat(messages: list[dict], tools: list[dict] | None = None, temperature: float = 0.1, max_tokens: int = 1500) -> dict:
    """Return the first choice's message dict, plus `_model`, `_provider`, `_failover`.
    Raises LLMUnavailable if no key is set, ServiceUnavailable if every provider failed."""
    provs = providers()
    if not provs:
        raise LLMUnavailable("GROQ_API_KEY is not set")
    cid = store.new_correlation_id()
    causes: dict[str, str] = {}
    policy = RetryPolicy(max_retries=rcfg.llm_max_retries(), max_wait_s=rcfg.llm_max_wait_s())
    for idx, p in enumerate(provs):
        breaker = get_breaker(p.name)
        for model in p.models:
            body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
            if tools:
                body["tools"] = tools
                body["tool_choice"] = "auto"

            def call(p=p, body=body, model=model):
                r = rhttp.client(60).post(f"{p.base_url}/chat/completions", json=body, headers={"Authorization": f"Bearer {p.api_key}"})
                if r.status_code in (404, 400) and "model" in r.text.lower():
                    raise _ModelRejected(f"{model} rejected: {r.text[:120]}")
                r.raise_for_status()
                try:
                    return r.json()["choices"][0]["message"]
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise rel_errors.InvalidAIOutput("malformed provider response") from exc

            res = execute(call, service=p.name, operation=f"chat:{model}", correlation_id=cid, policy=policy, breaker=breaker)
            if res.ok:
                msg = res.value
                msg["_model"] = model
                msg["_provider"] = p.name
                msg["_failover"] = idx > 0 or bool(causes)
                if msg["_failover"]:
                    store.record_recovery(cid, "failover", "succeeded", {"to": p.name, "model": model, "causes": causes})
                return msg
            code = res.classification.code if res.classification else "unknown"
            causes[f"{p.name}/{model}"] = res.reason if res.reason == "circuit_open" else code
            if res.reason == "circuit_open" or code in ("api_auth", "permission"):
                break                                   # same key / same breaker: the provider's other models would fail too
    store.record_recovery(cid, "failover", "failed", {"causes": causes})
    raise ServiceUnavailable("The AI model is unavailable (all providers failed: "
                             + ", ".join(f"{k}: {v}" for k, v in causes.items()) + ").", causes=causes)


def complete_text(system: str, user: str, temperature: float = 0.2, max_tokens: int = 600) -> str:
    msg = chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
               temperature=temperature, max_tokens=max_tokens)
    return (msg.get("content") or "").strip()


def chat_json(messages: list[dict], schema: dict, *, temperature: float = 0.0, max_tokens: int = 1500,
              max_reasks: int = 2) -> dict:
    """Structured output: parse + validate against `schema`; on invalid output re-ask up to `max_reasks` times, then
    raise InvalidAIOutput. Returns {"data", "provider", "model", "attempts"}."""
    msgs = list(messages)
    last: list[str] = []
    for i in range(max_reasks + 1):
        msg = chat(msgs, temperature=temperature, max_tokens=max_tokens)
        text = msg.get("content") or ""
        try:
            data = parse_json_text(text)
            last = validate(data, schema)
        except ValueError as exc:
            data, last = None, [f"not valid JSON ({type(exc).__name__})"]
        if not last:
            return {"data": data, "provider": msg.get("_provider"), "model": msg.get("_model"), "attempts": i + 1}
        store.record_error(InvalidAIOutput("; ".join(last)[:300]), service=msg.get("_provider") or "llm", operation="chat_json",
                           context={"errors": last[:5], "attempt": i + 1})
        msgs = msgs + [{"role": "assistant", "content": text[:2000]},
                       {"role": "user", "content": "Your previous reply was invalid (" + "; ".join(last)[:300]
                        + "). Reply again with ONLY one valid JSON value that matches the requested schema."}]
    raise InvalidAIOutput(redact_text("AI output failed validation after retries: " + "; ".join(last), 400))
