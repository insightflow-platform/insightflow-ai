"""Reliability layer (v2 section B): classifier, retry policy, circuit breakers, redaction, LLM failover, DLQ,
endpoints, global exception handler. Pure-logic tests need no database; the endpoint tests need the local Postgres."""
from __future__ import annotations

import random
import uuid

import httpx
import psycopg
import pytest

from tests.conftest import HAS_DB, SERVICE, needs_db


# ------------------------------------------------------------------ helpers
def http_status_error(status: int, headers: dict | None = None) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://provider.invalid/v1/chat/completions")
    resp = httpx.Response(status, headers=headers or {}, request=req)
    try:
        resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        return e
    raise AssertionError("status < 400")


@pytest.fixture
def clock():
    from app.services.reliability import clock as rclock
    c = rclock.ManualClock()
    rclock.set_clock(c)
    yield c
    rclock.set_clock(None)


@pytest.fixture
def transport():
    """Install an httpx.MockTransport for every outbound call made through reliability.http."""
    from app.services.reliability import http as rhttp
    holder = {}

    def install(handler):
        t = httpx.MockTransport(handler)
        rhttp.set_transport(t)
        holder["t"] = t
    yield install
    rhttp.set_transport(None)


@pytest.fixture(scope="module", autouse=True)
def db_cleanup():
    """Remove every reliability row written during this module (tests exercise the real tables)."""
    if not HAS_DB:
        yield
        return
    import os
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        start = conn.execute("SELECT now()").fetchone()[0]
        yield
        for t in ("error_events", "retry_attempts", "recovery_actions", "dead_letter_queue", "model_failures",
                  "notification_failures", "incident_escalations", "recovery_audit_logs"):
            conn.execute(f"DELETE FROM app.{t} WHERE created_at >= %s", (start,))
        conn.execute("DELETE FROM app.circuit_breaker_states WHERE updated_at >= %s", (start,))
    from app.services.reliability import circuit
    circuit.reset_registry()


# ------------------------------------------------------------------ classifier
CASES = [
    (dict(exc=psycopg.OperationalError("connection refused")), "db_connectivity", True),
    (dict(exc=psycopg.errors.SyntaxError('syntax error at or near "FORM"')), "sql_syntax", False),
    (dict(exc=psycopg.errors.UndefinedColumn('column "revenu" does not exist')), "sql_syntax", False),
    (dict(exc=psycopg.errors.QueryCanceled("canceling statement due to statement timeout")), "timeout", True),
    (dict(exc=psycopg.errors.InsufficientPrivilege("permission denied for table invoice_lines")), "permission", False),
    (dict(exc=psycopg.errors.UniqueViolation("duplicate key value")), "duplicate_data", False),
    (dict(exc=http_status_error(429, {"Retry-After": "3"}), service="groq"), "rate_limit", True),
    (dict(exc=http_status_error(401), service="groq"), "api_auth", False),
    (dict(exc=http_status_error(403), service="gmail"), "api_auth", False),
    (dict(exc=http_status_error(503), service="gemini"), "timeout", True),
    (dict(exc=http_status_error(500), service="slack"), "notification", True),
    (dict(exc=http_status_error(502), service="n8n"), "webhook", True),
    (dict(exc=http_status_error(422)), "schema_change", False),
    (dict(exc=httpx.ReadTimeout("t")), "timeout", True),
    (dict(exc=httpx.ReadTimeout("t"), service="n8n"), "webhook", True),
    (dict(exc=httpx.ConnectError("refused"), service="slack"), "notification", True),
    (dict(exc=__import__("json").JSONDecodeError("x", "y", 0)), "invalid_ai_output", True),
    (dict(exc=FileNotFoundError("model.json")), "missing_data", False),
    (dict(exc=RuntimeError("forecast_revenue model is not trained")), "missing_data", False),
    (dict(exc=UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")), "schema_change", False),
    (dict(message="HTTP 429 Too Many Requests"), "rate_limit", True),
    (dict(exc=RuntimeError("boom")), "backend", False),
]


@pytest.mark.parametrize("kw,code,retryable", CASES)
def test_classifier(kw, code, retryable):
    from app.services.reliability.classifier import classify
    c = classify(kw.get("exc"), service=kw.get("service"), message=kw.get("message"))
    assert (c.code, c.retryable) == (code, retryable)


def test_classifier_controlled_types():
    from app.services.reliability import errors as E
    from app.services.reliability.classifier import classify
    assert classify(E.SecurityViolation("x")).retryable is False
    assert classify(E.InvalidAIOutput("x")).code == "invalid_ai_output"
    u = classify(E.UnknownState("x"))
    assert u.unknown_state and not u.retryable and u.max_retries == 0
    assert classify(E.CircuitOpen("groq")).retryable is False
    assert classify(http_status_error(429, {"Retry-After": "7"}), service="groq").retry_after == 7.0


def test_classifier_guard_error_is_security():
    from app.services.reliability.classifier import classify
    from app.services.sql_guard import GuardError
    c = classify(GuardError("write_operation", "Only SELECT is allowed"))
    assert (c.code, c.retryable) == ("sql_security", False)


@needs_db
def test_classifier_table_matches_database_seed(client):
    from app.core import db
    from app.services.reliability.classifier import CATEGORIES
    rows = {r["code"]: (r["retryable"], r["severity"], r["max_attempts"]) for r in db.fetch_all("SELECT * FROM app.error_categories")}
    assert rows == CATEGORIES
    assert len(rows) >= 19


# ------------------------------------------------------------------ retry policy
def test_delays_are_5_15_30_60_120_with_20pct_jitter():
    from app.services.reliability.retry import RetryPolicy
    p = RetryPolicy(rng=random.Random(7))
    for n, base in enumerate((5, 15, 30, 60, 120), start=1):
        for _ in range(200):
            d = p.delay_for(n)
            assert base * 0.8 - 1e-6 <= d <= base * 1.2 + 1e-6
    assert p.base_delay(6) == 120 and p.base_delay(50) == 120      # plateau
    assert len({p.delay_for(2) for _ in range(20)}) > 1            # jitter actually varies


def test_retry_after_is_a_floor_and_a_cap_stops_waiting():
    from app.services.reliability.retry import RetryPolicy, execute
    from app.services.reliability.clock import ManualClock
    p = RetryPolicy(rng=random.Random(1))
    assert p.delay_for(1, retry_after=40) >= 40
    c = ManualClock()
    calls = {"n": 0}

    def limited():
        calls["n"] += 1
        raise http_status_error(429, {"Retry-After": "9999"})
    r = execute(limited, service="groq", operation="t", clock=c, record=False, policy=RetryPolicy(max_wait_s=60))
    assert not r.ok and r.reason == "wait_too_long" and calls["n"] == 1 and c.sleeps == []


def test_retries_then_succeeds_without_real_sleep(clock):
    from app.services.reliability.retry import execute
    n = {"i": 0}

    def flaky():
        n["i"] += 1
        if n["i"] < 4:
            raise httpx.ConnectError("refused")
        return "done"
    r = execute(flaky, service="n8n", operation="t", record=False)
    assert r.ok and r.value == "done" and r.attempts == 4 and len(r.waits) == 3
    assert [round(w) for w in r.waits][0] in range(4, 7)
    assert clock.total_slept == pytest.approx(sum(r.waits))


def test_exhausts_after_category_budget(clock):
    from app.services.reliability.retry import execute
    n = {"i": 0}

    def down():
        n["i"] += 1
        raise psycopg.OperationalError("connection refused")
    r = execute(down, service="postgres", operation="t", record=False)
    assert not r.ok and r.reason == "exhausted" and r.attempts == 6 == n["i"]      # 1 try + 5 retries
    for w, base in zip(r.waits, (5, 15, 30, 60, 120)):
        assert base * 0.8 <= w <= base * 1.2


@pytest.mark.parametrize("exc", [
    lambda: __import__("app.services.reliability.errors", fromlist=["x"]).SecurityViolation("blocked"),
    lambda: http_status_error(401),
    lambda: http_status_error(403),
    lambda: http_status_error(422),
    lambda: psycopg.errors.SyntaxError("syntax error"),
    lambda: __import__("app.services.reliability.errors", fromlist=["x"]).UnknownState("sent, no answer"),
    lambda: psycopg.errors.UniqueViolation("duplicate key"),
])
def test_never_retries_security_auth_validation_or_unknown_state(exc, clock):
    from app.services.reliability.retry import execute
    n = {"i": 0}

    def fn():
        n["i"] += 1
        raise exc()
    r = execute(fn, service="groq", operation="t", record=False)
    assert not r.ok and r.attempts == 1 == n["i"] and r.reason == "not_retryable" and clock.sleeps == []


def test_kill_is_not_swallowed(clock):
    from app.services.reliability.errors import ProcessKilled
    from app.services.reliability.retry import execute

    def die():
        raise ProcessKilled()
    with pytest.raises(ProcessKilled):
        execute(die, service="x", operation="t", record=False)


# ------------------------------------------------------------------ circuit breaker
def test_breaker_state_machine():
    from app.services.reliability.circuit import CircuitBreaker
    from app.services.reliability.clock import ManualClock
    c = ManualClock()
    b = CircuitBreaker("unit", failure_threshold=3, cooldown_s=30, clock=c, persist=False)
    assert b.state == "CLOSED" and b.allow()
    b.record_failure("e1"); b.record_failure("e2")
    assert b.state == "CLOSED"
    b.record_failure("e3")
    assert b.state == "OPEN" and not b.allow()
    c.advance(29)
    assert not b.allow()
    c.advance(2)
    assert b.allow() and b.state == "HALF_OPEN"
    assert not b.allow()                       # only one probe at a time
    b.record_failure("probe failed")
    assert b.state == "OPEN"
    c.advance(31)
    assert b.allow() and b.state == "HALF_OPEN"
    b.record_success()
    assert b.state == "CLOSED" and b.failure_count == 0


def test_success_resets_consecutive_failures():
    from app.services.reliability.circuit import CircuitBreaker
    b = CircuitBreaker("unit2", failure_threshold=3, persist=False)
    b.record_failure(); b.record_failure(); b.record_success(); b.record_failure(); b.record_failure()
    assert b.state == "CLOSED"


@needs_db
def test_breaker_state_survives_restart(client):
    from app.services.reliability import circuit
    name = "unit_" + uuid.uuid4().hex[:6]
    b = circuit.CircuitBreaker(name, failure_threshold=2)
    b.record_failure("x"); b.record_failure("y")
    assert b.state == "OPEN"
    again = circuit.CircuitBreaker(name)           # a "new process" loads from the database
    assert again.state == "OPEN" and again.last_error == "y"


# ------------------------------------------------------------------ redaction
def test_redaction_of_secrets_and_pii():
    from app.services.reliability.redact import redact_obj, redact_text
    dirty = ("postgresql://insightflow_app:S3cr3tPass@127.0.0.1:5433/insightflow failed; Authorization: Bearer abcdef1234567890XYZ; "
             "key=gsk_abcdefghijklmnop123456 AIzaSyA-1234567890abcdefghijklmnopqrstu token=xoxb-123456789012-abcdef "
             "user omar@example.com phone +44 7911 123456 password=hunter2 eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.sig12345678 "
             "https://hooks.slack.com/services/T000/B000/XXXXXXXX")
    out = redact_text(dirty)
    for leak in ("S3cr3tPass", "abcdef1234567890XYZ", "gsk_abcdefghijklmnop123456", "AIzaSyA", "xoxb-123456789012", "omar@example.com",
                 "7911 123456", "hunter2", "eyJhbGci", "T000/B000"):
        assert leak not in out, leak
    assert "insightflow_app" not in out or "S3cr3tPass" not in out
    obj = redact_obj({"password": "x", "nested": {"api_key": "k", "note": "mail a@b.co"}, "list": ["Bearer zzzzzzzzzzzzzz"], "n": 5,
                      "email": "a@b.co"})
    assert obj["password"] == obj["nested"]["api_key"] == obj["email"] == "[REDACTED]"
    assert "a@b.co" not in str(obj) and "zzzzzzzz" not in str(obj) and obj["n"] == 5


def test_redaction_keeps_ordinary_text_and_dates():
    from app.services.reliability.redact import redact_text
    s = "Revenue for 2011-11-01 10:30:00 was 1452115 across 4372 customers (invoice 536365)"
    assert redact_text(s) == s


# ------------------------------------------------------------------ json validation
def test_json_schema_subset():
    from app.services.reliability.jsonval import parse_json_text, validate
    schema = {"type": "object", "required": ["answer", "confidence"], "additionalProperties": False,
              "properties": {"answer": {"type": "string", "minLength": 1}, "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                             "tags": {"type": "array", "items": {"type": "string"}}, "kind": {"enum": ["a", "b"]}}}
    assert validate({"answer": "x", "confidence": 0.5, "tags": ["t"], "kind": "a"}, schema) == []
    bad = validate({"answer": "", "confidence": 2, "tags": [1], "kind": "z", "extra": 1}, schema)
    assert len(bad) == 5
    assert validate({"confidence": 0.1}, schema) == ["$: missing required 'answer'"]
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text('Sure! {"a": 1} hope that helps') == {"a": 1}
    with pytest.raises(ValueError):
        parse_json_text("not json at all")


# ------------------------------------------------------------------ LLM failover
@pytest.fixture
def llm_keys(monkeypatch):
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", "gsk_unit_test_key_000000")
    monkeypatch.setattr(s, "gemini_api_key", "AIzaUnitTestKey00000000000000")
    from app.services.reliability import circuit
    circuit.reset_registry()
    for name in ("groq", "gemini"):
        circuit.get_breaker(name).persist = False
    yield
    circuit.reset_registry()


def _ok(content="hello"):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})


def test_llm_without_keys_behaves_like_v1():
    from app.services import llm
    assert llm.available() is False
    with pytest.raises(llm.LLMUnavailable, match="GROQ_API_KEY is not set"):
        llm.chat([{"role": "user", "content": "hi"}])
    assert issubclass(llm.ServiceUnavailable, llm.LLMUnavailable)


def test_llm_groq_primary_records_provider(llm_keys, transport, clock):
    from app.services import llm
    transport(lambda req: _ok("from groq"))
    m = llm.chat([{"role": "user", "content": "hi"}])
    assert m["content"] == "from groq" and m["_provider"] == "groq" and m["_failover"] is False and m["_model"]


def test_llm_rate_limit_retry_after_then_success(llm_keys, transport, clock):
    from app.services import llm
    seen = []

    def h(req):
        seen.append(req.url.host)
        return httpx.Response(429, headers={"Retry-After": "4"}, json={"error": "rate"}) if len(seen) == 1 else _ok("second try")
    transport(h)
    m = llm.chat([{"role": "user", "content": "hi"}])
    assert m["_provider"] == "groq" and len(seen) == 2
    assert len(clock.sleeps) == 1 and clock.sleeps[0] >= 4.0          # Retry-After honoured, no real sleep


def test_llm_fails_over_to_gemini(llm_keys, transport, clock):
    from app.services import llm

    def h(req):
        return httpx.Response(500, text="down") if "groq" in req.url.host else _ok("from gemini")
    transport(h)
    m = llm.chat([{"role": "user", "content": "hi"}])
    assert m["_provider"] == "gemini" and m["_failover"] is True and m["content"] == "from gemini"


def test_llm_auth_failure_fails_over_without_retrying(llm_keys, transport, clock):
    from app.services import llm
    groq_calls = []

    def h(req):
        if "groq" in req.url.host:
            groq_calls.append(1)
            return httpx.Response(401, json={"error": "bad key"})
        return _ok("gemini answers")
    transport(h)
    m = llm.chat([{"role": "user", "content": "hi"}])
    assert m["_provider"] == "gemini" and len(groq_calls) == 1 and clock.sleeps == []


def test_llm_all_providers_down_is_controlled_and_leaks_nothing(llm_keys, transport, clock):
    from app.services import llm
    transport(lambda req: httpx.Response(503, text="gsk_unit_test_key_000000 exploded"))
    with pytest.raises(llm.ServiceUnavailable) as ei:
        llm.chat([{"role": "user", "content": "hi"}])
    msg = str(ei.value)
    assert "gsk_unit_test_key" not in msg and "AIzaUnit" not in msg and "unavailable" in msg.lower()
    assert set(ei.value.causes) >= {"groq/openai/gpt-oss-120b"} or ei.value.causes


def test_llm_open_breaker_skips_provider(llm_keys, transport, clock):
    from app.services import llm
    from app.services.reliability.circuit import get_breaker
    get_breaker("groq").force("OPEN")
    called = []

    def h(req):
        called.append(req.url.host)
        return _ok("g")
    transport(h)
    m = llm.chat([{"role": "user", "content": "hi"}])
    assert m["_provider"] == "gemini" and not any("groq" in h_ for h_ in called)


def test_llm_chat_json_reasks_then_validates(llm_keys, transport, clock):
    from app.services import llm
    replies = iter(["I think the answer is 42", '{"answer": 42}', ])
    transport(lambda req: _ok(next(replies)))
    schema = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "integer"}}}
    out = llm.chat_json([{"role": "user", "content": "q"}], schema)
    assert out["data"] == {"answer": 42} and out["attempts"] == 2 and out["provider"] == "groq"


def test_llm_chat_json_gives_up_with_controlled_error(llm_keys, transport, clock):
    from app.services import llm
    transport(lambda req: _ok("never json"))
    with pytest.raises(llm.InvalidAIOutput):
        llm.chat_json([{"role": "user", "content": "q"}], {"type": "object"}, max_reasks=2)


# ------------------------------------------------------------------ endpoints
@pytest.fixture(scope="module")
def role_headers(client):
    from app.core import db
    from app.core.security import hash_password
    out = {}
    for role in ("viewer", "analyst", "manager"):
        u = f"pytest_{role}"
        db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)
                      ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role""",
                   (u, u, hash_password("pytest-pass-123"), role))
        # token minted directly: /auth/login is rate limited per IP (10 per 5 min) and the whole suite shares that budget
        from app.core.security import create_token
        out[role] = {"Authorization": f"Bearer {create_token(u, role, u)}"}
    return out


@needs_db
def test_error_report_requires_auth_and_redacts(client, user_headers):
    body = {"source": "n8n", "service": "n8n", "workflow": "WF-test", "message": "failed calling https://u:pw123@host/db "
            "with Bearer abcdefghijkl1234 for ceo@corp.com", "context": {"api_key": "k-123", "note": "call +44 7911 123456"}}
    assert client.post("/errors/report", json=body).status_code == 401
    r = client.post("/errors/report", headers=SERVICE, json=body)
    assert r.status_code == 200, r.text
    eid = r.json()["error_id"]
    d = client.get(f"/errors/{eid}", headers=user_headers).json()["error"]
    blob = str(d)
    for leak in ("pw123", "abcdefghijkl1234", "ceo@corp.com", "k-123", "7911 123456"):
        assert leak not in blob
    # same failure again inside the dedup window -> same row, occurrences + 1
    r2 = client.post("/errors/report", headers=SERVICE, json=body).json()
    assert r2["error_id"] == eid and r2["occurrences"] == 2


@needs_db
def test_frontend_report_via_user_token(client, role_headers):
    r = client.post("/errors/report", headers=role_headers["viewer"],
                    json={"source": "backend", "service": "api", "message": "TypeError: x is undefined at Page.tsx:10"})
    assert r.status_code == 200 and r.json()["category"] == "frontend"       # a user token can only report frontend errors


@needs_db
def test_error_report_validation(client):
    assert client.post("/errors/report", headers=SERVICE, json={"message": ""}).status_code == 422
    assert client.post("/errors/report", headers=SERVICE, json={"message": "x", "status_code": 999}).status_code == 422


@needs_db
def test_error_listing_needs_manager(client, user_headers, role_headers):
    assert client.get("/errors").status_code == 401
    assert client.get("/errors", headers=role_headers["viewer"]).status_code == 403
    assert client.get("/errors", headers=role_headers["analyst"]).status_code == 403
    assert client.get("/errors", headers=role_headers["manager"]).status_code == 200
    assert client.get("/errors/err_doesnotexist", headers=user_headers).status_code == 404
    assert "items" in client.get("/errors?category=frontend&limit=5", headers=user_headers).json()


@needs_db
def test_error_dedup_constraint_in_database(client):
    from app.core import db
    fp = "fp_" + uuid.uuid4().hex
    q = """INSERT INTO app.error_events (error_id, correlation_id, category, severity, retryable, fingerprint, window_start)
           VALUES (%s, 'c', 'unknown', 'low', false, %s, date_trunc('minute', now()))"""
    db.execute(q, ("err_" + uuid.uuid4().hex[:12], fp))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(q, ("err_" + uuid.uuid4().hex[:12], fp))


@needs_db
def test_metrics_shape_and_math(client, user_headers):
    from app.services.reliability import store
    cid = store.new_correlation_id()
    a = store.record_error(RuntimeError("metrics-a " + cid), service="unit_metrics", correlation_id=cid, injected=False)
    b = store.record_error(RuntimeError("metrics-b " + cid), service="unit_metrics", correlation_id=cid, injected=False)
    store.mark_error(a.error_id, "recovered")
    m = client.get("/reliability/metrics?days=1", headers=user_headers).json()
    for k in ("total_events", "recovered", "unresolved", "recovery_success_rate", "mttd_s", "mttr_s", "retry_success_rate", "dlq_size",
              "availability", "trend_by_day", "by_category"):
        assert k in m
    assert m["recovered"] >= 1 and m["unresolved"] >= 1 and m["total_events"] >= m["recovered"] + m["unresolved"] - 0
    assert m["recovery_success_rate"] == pytest.approx(m["recovered"] / (m["recovered"] + m["unresolved"]), abs=1e-4)
    assert b.error_id != a.error_id


@needs_db
def test_health_services_never_invents_green(client, user_headers, transport, monkeypatch):
    from app.core.config import get_settings
    from app.services.reliability import health
    s = get_settings()
    monkeypatch.setattr(s, "groq_api_key", ""); monkeypatch.setattr(s, "gemini_api_key", "")
    monkeypatch.setattr(s, "n8n_api_url", ""); monkeypatch.setattr(s, "n8n_api_key", "")
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False); monkeypatch.delenv("GMAIL_ACCESS_TOKEN", raising=False)
    transport(lambda req: httpx.Response(200, json={"success": True}))
    health.clear_cache()
    r = client.get("/health/services?refresh=true", headers=user_headers).json()
    by = {x["service"]: x for x in r["services"]}
    assert set(by) == {"groq", "gemini", "postgres", "slack", "gmail", "quickchart", "ml_api", "n8n"}
    for name in ("groq", "gemini", "slack", "gmail", "n8n"):
        assert by[name]["status"] == "unconfigured" and by[name]["configured"] is False and by[name]["latency_ms"] is None
    assert by["postgres"]["status"] == "healthy" and by["postgres"]["latency_ms"] is not None
    assert by["quickchart"]["status"] == "healthy"
    assert client.get("/health/services").status_code == 401


@needs_db
def test_health_configured_provider_real_call_guarded_by_breaker(client, user_headers, transport, monkeypatch):
    from app.core.config import get_settings
    from app.services.reliability import health
    from app.services.reliability.circuit import get_breaker
    monkeypatch.setattr(get_settings(), "groq_api_key", "gsk_health_test_key_0000")
    get_breaker("groq").reset("test")
    transport(lambda req: httpx.Response(401, json={"error": "invalid key"}))
    health.clear_cache()
    g = {x["service"]: x for x in client.get("/health/services?refresh=true", headers=user_headers).json()["services"]}["groq"]
    assert g["status"] == "down" and "authentication" in g["detail"]
    transport(lambda req: httpx.Response(200, json={"data": []}))
    health.clear_cache()
    g = {x["service"]: x for x in client.get("/health/services?refresh=true", headers=user_headers).json()["services"]}["groq"]
    assert g["status"] == "healthy"
    get_breaker("groq").reset("test")


@needs_db
def test_circuit_endpoints_and_roles(client, user_headers, role_headers):
    assert client.get("/circuits", headers=role_headers["viewer"]).status_code == 403
    r = client.get("/circuits", headers=role_headers["manager"]).json()["circuits"]
    assert {c["service"] for c in r} >= {"groq", "gemini", "postgres", "slack", "gmail", "quickchart", "ml_api", "n8n"}
    assert client.post("/circuits", headers=role_headers["manager"], json={"service": "slack", "action": "open"}).status_code == 403
    assert client.post("/circuits", headers=user_headers, json={"service": "nope", "action": "open"}).status_code == 404
    o = client.post("/circuits", headers=user_headers, json={"service": "quickchart", "action": "open"}).json()
    assert o["state"] == "OPEN"
    rs = client.post("/circuits/quickchart/reset", headers=user_headers).json()
    assert rs["state"] == "CLOSED"
    from app.core import db
    n = db.fetch_one("SELECT count(*) AS n FROM app.recovery_audit_logs WHERE target_id = 'quickchart' AND outcome = 'ok'")["n"]
    d = db.fetch_one("SELECT count(*) AS n FROM app.recovery_audit_logs WHERE action = 'circuit_set' AND outcome = 'denied'")["n"]
    assert n >= 2 and d >= 1


@needs_db
def test_dlq_endpoints(client, user_headers, role_headers):
    from app.services.reliability import dlq, store
    cid = store.new_correlation_id()
    ok = dlq.enqueue(service="slack", operation="unit.op", payload={"text": "hi ceo@corp.com"}, error_code="notification",
                     correlation_id=cid, attempts=6, idempotency_key="unit-" + cid)
    same = dlq.enqueue(service="slack", operation="unit.op", payload={}, error_code="notification", correlation_id=cid,
                       idempotency_key="unit-" + cid)
    assert ok["created"] and not same["created"] and same["dlq_id"] == ok["dlq_id"]            # idempotent
    assert "ceo@corp.com" not in str(ok["payload"])
    sec = dlq.enqueue(service="api", operation="unit.sec", payload={}, error_code="sql_security", correlation_id=cid,
                      retry_eligible=True, idempotency_key="unit-sec-" + cid)
    assert sec["retry_eligible"] is False                                                       # security: never eligible
    assert client.get("/dlq", headers=role_headers["viewer"]).status_code == 403
    lst = client.get("/dlq?status=pending", headers=role_headers["manager"]).json()
    assert any(i["dlq_id"] == ok["dlq_id"] for i in lst["items"])
    assert client.post(f"/dlq/{sec['dlq_id']}/retry", headers=user_headers).status_code == 409
    assert client.post(f"/dlq/{ok['dlq_id']}/retry", headers=role_headers["manager"]).status_code == 403
    assert client.post("/dlq/99999999/retry", headers=user_headers).status_code == 404
    assert client.post(f"/dlq/{ok['dlq_id']}/resolve", headers=user_headers, json={"note": "handled by hand"}).json()["status"] == "resolved"
    assert client.post(f"/dlq/{ok['dlq_id']}/archive", headers=user_headers).status_code == 409   # already closed
    assert client.post(f"/dlq/{sec['dlq_id']}/archive", headers=user_headers).json()["status"] == "archived"


@needs_db
def test_fault_injection_endpoint_gated_and_flagged(client, user_headers, role_headers, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "app_env", "production")
    monkeypatch.delenv("FAULT_INJECTION_ENABLED", raising=False)
    assert client.post("/reliability/fault-injection/rate_limit", headers=user_headers).status_code == 403
    monkeypatch.setenv("FAULT_INJECTION_ENABLED", "true")
    assert client.post("/reliability/fault-injection/rate_limit", headers=role_headers["manager"]).status_code == 403
    assert client.post("/reliability/fault-injection/nope", headers=user_headers).status_code == 404
    r = client.post("/reliability/fault-injection/rate_limit", headers=user_headers).json()
    assert r["injected"] is True and r["attempts"] == 6 and len(r["waits_s"]) == 5 and all(w >= 7 for w in r["waits_s"])
    assert client.post("/reliability/fault-injection/sql_security", headers=user_headers).json()["attempts"] == 1
    u = client.post("/reliability/fault-injection/unknown_state", headers=user_headers).json()
    assert u["status"] == "unknown_state" and u["attempts"] == 1 and u["retry_eligible"] is False
    c = client.post("/reliability/fault-injection/circuit_breaker", headers=user_headers).json()
    assert c["state_after_failures"] == "OPEN" and c["short_circuited"] and c["state_after_probe"] == "CLOSED"
    from app.core import db
    assert db.fetch_one("SELECT count(*) AS n FROM app.error_events WHERE injected AND service = 'fault_injection'")["n"] >= 3
    assert db.fetch_one("SELECT count(*) AS n FROM app.error_events WHERE NOT injected AND service = 'fault_injection'")["n"] == 0
    monkeypatch.setattr(get_settings(), "app_env", "development")
    monkeypatch.delenv("FAULT_INJECTION_ENABLED")
    assert client.get("/reliability/fault-injection", headers=user_headers).status_code == 200


@needs_db
def test_global_handler_returns_generic_message_with_error_id(client):
    from fastapi.testclient import TestClient
    from app.main import app

    def boom():
        raise RuntimeError("kaboom postgresql://insightflow_app:TopSecret99@127.0.0.1:5433/insightflow for dev@corp.com")
    app.add_api_route("/__test/boom", boom, methods=["GET"])
    try:
        c = TestClient(app, raise_server_exceptions=False)          # no `with`: do not re-run the lifespan (it closes the shared pools)
        r = c.get("/__test/boom", headers={"X-Correlation-ID": "cor_unit_test_0001"})
        assert r.status_code == 500
        body = r.json()
        assert set(body) == {"detail", "code", "error_id", "correlation_id"} and body["error_id"].startswith("err_")
        assert "kaboom" not in r.text and "TopSecret99" not in r.text and "Traceback" not in r.text
        assert r.headers["x-correlation-id"] == "cor_unit_test_0001" == body["correlation_id"]
        from app.core import db
        row = db.fetch_one("SELECT message, category, context FROM app.error_events WHERE error_id = %s", (body["error_id"],))
        assert row and "TopSecret99" not in str(row) and "dev@corp.com" not in str(row) and row["category"] == "backend"
        assert c.get("/health").headers["x-correlation-id"].startswith("cor_")
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/__test/boom"]


@needs_db
def test_purge_function_removes_only_old_closed_rows(client):
    from app.core import db
    old = "err_old" + uuid.uuid4().hex[:8]
    keep = "err_new" + uuid.uuid4().hex[:8]
    ins = """INSERT INTO app.error_events (error_id, correlation_id, category, severity, retryable, fingerprint, window_start, created_at, status)
             VALUES (%s, 'c', 'unknown', 'low', false, %s, now(), %s, %s)"""
    db.execute(ins, (old, old, "2000-01-01", "resolved"))
    db.execute(ins, (keep, keep, "2000-01-01", "open"))             # old but still open: kept
    n = db.fetch_one("SELECT app.purge_reliability(90) AS n")["n"]
    assert n >= 1
    assert db.fetch_one("SELECT 1 AS x FROM app.error_events WHERE error_id = %s", (old,)) is None
    assert db.fetch_one("SELECT 1 AS x FROM app.error_events WHERE error_id = %s", (keep,)) is not None
    db.execute("DELETE FROM app.error_events WHERE error_id = %s", (keep,))


@needs_db
def test_notify_unconfigured_is_honest(client, monkeypatch):
    from app.services.reliability import notify
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("GMAIL_ACCESS_TOKEN", raising=False)
    assert notify.send_slack("x") == {"sent": False, "status": "unconfigured"}
    assert notify.send_gmail("a@b.co", "s", "b")["status"] == "unconfigured"
    assert notify.send_webhook("", {})["status"] == "unconfigured"


@needs_db
def test_n8n_dlq_enqueue_idempotent_and_service_only(client, user_headers):
    ex = "ex" + uuid.uuid4().hex[:8]
    body = {"workflow": "WF-test", "execution_id": ex, "reason": "retry budget used; token=abc123secret", "node": "HTTP",
            "category": "timeout", "retry_history": [{"attempt": 1, "status": "error"}], "required_action": "re-run by hand",
            "payload": {"api_key": "k-999", "note": "mail ceo@corp.com"}}
    assert client.post("/dlq", json=body).status_code == 401
    assert client.post("/dlq", headers=user_headers, json=body).status_code == 403          # an admin user token is not the service key
    a = client.post("/dlq", headers=SERVICE, json=body)
    b = client.post("/dlq", headers=SERVICE, json=body)
    assert a.status_code == 201 and a.json()["created"] and b.status_code == 200 and b.json()["duplicate"]
    assert a.json()["dlq_id"] == b.json()["dlq_id"] and a.json()["retry_eligible"] is False
    from app.core import db
    row = db.fetch_one("SELECT payload, attempts FROM app.dead_letter_queue WHERE dlq_id = %s", (a.json()["dlq_id"],))
    assert row["attempts"] == 1 and row["payload"]["execution_id"] == ex
    assert not any(x in str(row["payload"]) for x in ("abc123secret", "k-999", "ceo@corp.com"))
    assert client.post("/dlq", headers=SERVICE, json={"workflow": "x"}).status_code == 422


@needs_db
def test_n8n_recovery_action_updates_error_event(client, user_headers):
    from app.core import db
    rep = client.post("/errors/report", headers=SERVICE, json={"message": "recovery-action test " + uuid.uuid4().hex, "service": "n8n"}).json()
    eid = rep["error_id"]
    assert client.post("/recovery/actions", headers=user_headers, json={"error_id": eid, "strategy": "retry", "status": "succeeded"}).status_code == 403
    assert client.post("/recovery/actions", headers=SERVICE, json={"error_id": "err_nope", "strategy": "retry", "status": "failed"}).status_code == 404
    assert client.post("/recovery/actions", headers=SERVICE, json={"strategy": "retry", "status": "failed"}).status_code == 422
    failed = client.post("/recovery/actions", headers=SERVICE, json={"error_id": eid, "strategy": "retry", "status": "failed", "attempts": 1})
    assert failed.status_code == 201 and failed.json()["event_marked_recovered"] is False
    ok = client.post("/recovery/actions", headers=SERVICE, json={"error_id": eid, "strategy": "retry", "status": "succeeded", "attempts": 2,
                                                                "details": {"password": "p", "retry_execution": "77"}})
    assert ok.status_code == 201 and ok.json()["event_marked_recovered"] is True
    ev = db.fetch_one("SELECT status, recovered_at FROM app.error_events WHERE error_id = %s", (eid,))
    assert ev["status"] == "recovered" and ev["recovered_at"] is not None
    acts = db.fetch_all("SELECT status, details FROM app.recovery_actions WHERE error_id = %s ORDER BY action_id", (eid,))
    assert [a["status"] for a in acts] == ["failed", "succeeded"] and "p" != acts[1]["details"]["password"]
    assert db.fetch_one("SELECT count(*) AS n FROM app.recovery_audit_logs WHERE action = 'recovery_action' AND target_id = %s", (eid,))["n"] == 2
