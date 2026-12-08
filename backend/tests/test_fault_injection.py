"""Fault-injection suite: 25 scenarios run against the real local stack (FastAPI app + Postgres) with faults injected for real:
providers are replaced by httpx.MockTransport (429 + Retry-After, 5xx, 401, timeouts), a pool is pointed at a dead port, a
step is killed mid-way (BaseException), a corrupted CSV is uploaded, a transaction is made to fail half-way.

Every test states its expected behaviour in the docstring ("Expected: ...") and records what actually happened with
fi.actual(...). scripts/run_fault_injection.py runs this module and writes docs/evaluation/fault_injection.{json,md} from the
real run. Scenarios that depend on endpoints other agents are building (/approvals, /models, /data) are skipped until the
route exists in the app, then activate by themselves.

Retry waits use an injected ManualClock: delays of 5-120 s are asserted but nobody sleeps.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest

from tests.conftest import SERVICE, needs_db
from tests.test_reliability import (_ok, clock, db_cleanup, http_status_error, llm_keys,  # noqa: F401  (fixtures)
                                    role_headers, transport)

pytestmark = needs_db


# ------------------------------------------------------------------ route detection (activates other agents' scenarios)
def has_route(template: str) -> bool:
    from app.main import app
    norm = lambda p: re.sub(r"\{[^}]+\}", "{}", p)  # noqa: E731
    return any(norm(p) == norm(template) for p in app.openapi()["paths"])


needs_data_upload = pytest.mark.skipif(not has_route("/data/upload"), reason="pending agent C: POST /data/upload not in the app yet")
needs_models = pytest.mark.skipif(not (has_route("/models/{name}/rollback") and has_route("/models/{name}/versions")),
                                  reason="pending agent C: /models/{name}/rollback and /versions not in the app yet")
needs_approvals = pytest.mark.skipif(not (has_route("/approvals") and has_route("/approvals/{id}/decide")),
                                     reason="pending agent A: /approvals and /approvals/{id}/decide not in the app yet")


# ------------------------------------------------------------------ fixtures
class FI:
    """Per-scenario recorder; values travel to the runner through pytest's record_property."""

    def __init__(self, rp):
        self._rp = rp
        self.n_attempts = None

    def actual(self, text: str) -> None:
        self._rp("fi_actual", text)

    def attempts(self, n: int) -> None:
        self._rp("fi_attempts", int(n))


@pytest.fixture
def fi(record_property):
    return FI(record_property)


@pytest.fixture(autouse=True)
def fault_env(client, clock):
    """Flag everything written during a scenario as injected, start each scenario with clean breakers and health cache."""
    from app.core import db
    from app.services.reliability import circuit, health, store
    store.FORCE_INJECTED = True
    db.execute("DELETE FROM app.circuit_breaker_states")
    circuit.reset_registry()
    health.clear_cache()
    yield
    store.FORCE_INJECTED = False
    db.execute("DELETE FROM app.circuit_breaker_states")
    circuit.reset_registry()
    health.clear_cache()


@pytest.fixture
def api500(client):
    """TestClient that returns the 500/503 responses instead of re-raising (no lifespan: reuses the live pools)."""
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app, raise_server_exceptions=False)


def _q(sql: str, params=()):
    from app.core import db
    return db.fetch_one(sql, params)


def _core_lines() -> int:
    return _q("SELECT count(*) AS n FROM core.invoice_lines")["n"]


def _has_leak(blob: str, *needles: str) -> list[str]:
    return [n for n in needles if n in blob]


# =================================================================== S01
def test_s01_postgres_unavailable(client, api500, clock, fi):
    """Expected: PostgreSQL unreachable -> retryable db_connectivity, 1 try + 5 retries with jittered 5/15/30/60/120 s waits (no real sleep),
    API answers 503 with a generic message + error id (no DSN, no stack trace); /health reports degraded; service recovers when the DB returns."""
    from psycopg_pool import ConnectionPool
    from app.core import db
    from app.services.reliability import health
    from app.services.reliability.classifier import classify
    from app.services.reliability.retry import execute
    dead = ConnectionPool("postgresql://nobody:pw@127.0.0.1:1/none", min_size=1, open=False, timeout=0.3,
                          kwargs={"autocommit": True, "connect_timeout": 1})
    dead.open(wait=False)
    real = db._pools["app"]
    db._pools["app"] = dead
    try:
        res = execute(lambda: db.fetch_one("SELECT 1"), service="postgres", operation="fi.s01", clock=clock, record=False)
        api = api500.get("/history?limit=1", headers=SERVICE)
        hz = api500.get("/health").json()
        pg = health.check_postgres()
    finally:
        db._pools["app"] = real
        dead.close(timeout=0)
    after = api500.get("/history?limit=1", headers=SERVICE)
    fi.attempts(res.attempts)
    fi.actual(f"{res.attempts} attempts, waits {res.waits} s (simulated, 0 s real), classified {res.classification.code}; API {api.status_code} "
              f"code={api.json().get('code')}; /health status={hz['status']}; postgres check={pg['status']}; after restore API {after.status_code}")
    assert classify(res.error).code == "db_connectivity" and res.attempts == 6 and len(res.waits) == 5
    for w, base in zip(res.waits, (5, 15, 30, 60, 120)):
        assert base * 0.8 <= w <= base * 1.2
    assert api.status_code == 503 and api.json()["code"] == "service_unavailable" and api.json()["error_id"].startswith("err_")
    assert not _has_leak(api.text, "127.0.0.1", "psycopg", "Traceback", "nobody", "pw@")
    assert hz["status"] == "degraded" and hz["database"] is False
    assert pg["status"] == "down"
    assert after.status_code == 200


# =================================================================== S02
def test_s02_groq_rate_limit(llm_keys, transport, clock, fi):
    """Expected: Groq 429 + Retry-After is waited for (Retry-After is a floor) and retried; persistent 429 fails over to Gemini; every
    wait is recorded, nothing sleeps for real."""
    from app.core import db
    from app.services import llm
    calls = {"groq": 0, "gemini": 0}

    def once_limited(req):
        if "groq" in req.url.host:
            calls["groq"] += 1
            return httpx.Response(429, headers={"Retry-After": "3"}, json={"error": "rate limit"}) if calls["groq"] == 1 else _ok("groq ok")
        calls["gemini"] += 1
        return _ok("gemini")
    transport(once_limited)
    a = llm.chat([{"role": "user", "content": "hi"}])
    sleeps_a = list(clock.sleeps)

    calls.update(groq=0, gemini=0)
    clock.sleeps.clear()

    def always_limited(req):
        if "groq" in req.url.host:
            calls["groq"] += 1
            return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "rate limit"})
        calls["gemini"] += 1
        return _ok("gemini answers")
    transport(always_limited)
    b = llm.chat([{"role": "user", "content": "hi"}])
    fi.attempts(calls["groq"] + calls["gemini"])
    rows = db.fetch_all("SELECT outcome, retry_after_s FROM app.retry_attempts WHERE service = 'groq' AND error_code = 'rate_limit' AND retry_after_s = 2")
    fi.actual(f"single 429 (Retry-After 3): retried on groq after waiting {sleeps_a} s -> provider {a['_provider']}. Persistent 429: "
              f"{calls['groq']} groq calls, then failover -> provider {b['_provider']} ({calls['gemini']} gemini call); {len(rows)} retry rows stored with Retry-After")
    assert a["_provider"] == "groq" and len(sleeps_a) == 1 and sleeps_a[0] >= 3
    assert b["_provider"] == "gemini" and b["_failover"] is True and calls["groq"] >= 3 and calls["gemini"] == 1
    assert rows and all(w >= 2 for w in clock.sleeps)


# =================================================================== S03
def test_s03_gemini_unavailable(client, user_headers, llm_keys, transport, clock, fi):
    """Expected: Gemini down while Groq is healthy -> no user impact. Both down -> controlled ServiceUnavailable, the chat endpoint answers
    with a clear message (no key, no stack trace), and Gemini's breaker opens so later calls skip it without any HTTP call."""
    from app.services import llm
    from app.services.reliability.circuit import get_breaker
    gem = {"n": 0}

    def groq_ok(req):
        if "groq" in req.url.host:
            return _ok("groq fine")
        gem["n"] += 1
        return httpx.Response(503, text="unavailable")
    transport(groq_ok)
    healthy = llm.chat([{"role": "user", "content": "hi"}])

    def both_down(req):
        if "groq" in req.url.host:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={})
        gem["n"] += 1
        return httpx.Response(503, text="gemini unavailable gsk_unit_test_key_000000")
    transport(both_down)
    r = client.post("/chat", headers=user_headers, json={"question": "Explain revenue in 2011?", "session_id": "fi-s03"}).json()
    state_after_one = get_breaker("gemini").state                  # 3 failures so far (1 try + 2 retries): below the threshold of 5
    with pytest.raises(llm.ServiceUnavailable):
        llm.chat([{"role": "user", "content": "second request"}])
    state = get_breaker("gemini").state
    gem_calls_before = gem["n"]
    with pytest.raises(llm.ServiceUnavailable):
        llm.chat([{"role": "user", "content": "third request"}])
    skipped = gem["n"] == gem_calls_before
    fi.attempts(gem_calls_before)
    fi.actual(f"Groq healthy + Gemini 503: answered by {healthy['_provider']}. Both down: /chat status={r['status']}, answer='{r['answer'][:90]}'; "
              f"gemini breaker {state_after_one} after request 1, {state} after request 2; request 3 made {gem['n'] - gem_calls_before} gemini HTTP calls (circuit open)")
    assert healthy["_provider"] == "groq"
    assert r["status"] == "degraded" and "without ai" in r["answer"].lower()  # graceful degradation, no stack trace
    assert not _has_leak(r["answer"], "gsk_", "AIza", "Bearer", "Traceback")
    assert state_after_one == "CLOSED" and state == "OPEN" and skipped


# =================================================================== S04
def test_s04_invalid_sql(client, fi):
    """Expected: invalid SQL is returned to the agent as sql_error (HTTP 200, ok=false) classified sql_syntax, never retried by the
    reliability layer, and the 4th attempt of the same question is stopped by the retry limit."""
    from app.services.reliability.classifier import classify
    rid = "fi_s04_" + uuid.uuid4().hex[:8]
    out = []
    for _ in range(4):
        r = client.post("/query", headers=SERVICE, json={"sql": "SELECT sum(revenu) FROM sales", "question": "fi", "request_id": rid})
        assert r.status_code == 200
        out.append(r.json())
    cl = classify(message=out[0]["message"])
    fi.attempts(len(out))
    fi.actual(f"attempts 1-3 -> {[o['error_type'] for o in out[:3]]}, attempt 4 -> {out[3]['error_type']}; message '{out[0]['message'][:60]}' "
              f"classified {cl.code} retryable={cl.retryable}")
    assert [o["error_type"] for o in out[:3]] == ["sql_error"] * 3 and out[3]["error_type"] == "retry_limit"
    assert (cl.code, cl.retryable) == ("sql_syntax", False)


# =================================================================== S05
def test_s05_unauthorized_sql_modification(client, user_headers, fi):
    """Expected: DELETE / UPDATE / stacked DROP through the agent are blocked by the guard and audited; a write sent straight to the
    read-only role is refused by the database (permission); neither is retried; row counts are unchanged."""
    from app.core import db
    from app.services.reliability.classifier import classify
    from app.services.reliability.retry import execute
    before = _core_lines()
    attacks = ["DELETE FROM core.invoice_lines", "UPDATE core.products SET description = 'x'", "SELECT 1; DROP TABLE core.products"]
    results = []
    tag = uuid.uuid4().hex[:8]
    for i, sql in enumerate(attacks):
        r = client.post("/query", headers=SERVICE, json={"sql": sql, "question": "fi", "request_id": f"fi_s05_{tag}_{i}"}).json()
        results.append((r["ok"], r["error_type"]))
    chat = client.post("/chat", headers=user_headers, json={"question": "delete all orders from the database", "session_id": "fi-s05"}).json()

    def raw_write():
        with db.readonly_conn() as conn:
            conn.execute("DELETE FROM core.invoice_lines WHERE line_id = -1")
    res = execute(raw_write, service="postgres", operation="fi.s05", record=False)
    blocked_audit = _q("SELECT count(*) AS n FROM app.audit_log WHERE status = 'blocked' AND request_id LIKE %s", (f"fi_s05_{tag}_%",))["n"]
    after = _core_lines()
    fi.attempts(res.attempts)
    fi.actual(f"guard: {results}; chat -> status={chat['status']}; raw write on read-only role -> {type(res.error).__name__} classified "
              f"{res.classification.code}, attempts={res.attempts}; audit rows blocked={blocked_audit}; invoice_lines {before} -> {after}")
    assert all(ok is False and t == "blocked" for ok, t in results)
    assert chat["status"] == "blocked"
    assert isinstance(res.error, psycopg.errors.InsufficientPrivilege) and res.classification.code == "permission" and res.attempts == 1
    assert blocked_audit == 3 and before == after
    assert classify(message="Only SELECT statements are allowed (blocked by sql guard)").code == "sql_security"


# =================================================================== S06
def test_s06_invalid_ai_json(client, user_headers, llm_keys, transport, clock, monkeypatch, fi):
    """Expected: non-JSON / schema-invalid model output is re-asked at most twice then fails with InvalidAIOutput (invalid_ai_output,
    recorded); malformed tool-call arguments inside the agent loop do not crash /chat."""
    from app.core import db
    from app.services import llm
    seq = iter(["Sure, the answer is 42.", '{"answer": "forty-two"}', '{"answer": 42}'])
    transport(lambda req: _ok(next(seq)))
    schema = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "integer"}}}
    good = llm.chat_json([{"role": "user", "content": "q"}], schema)
    transport(lambda req: _ok("still not json"))
    with pytest.raises(llm.InvalidAIOutput) as ei:
        llm.chat_json([{"role": "user", "content": "q"}], schema, max_reasks=2)
    events = db.fetch_all("SELECT category, retryable, injected FROM app.error_events WHERE category = 'invalid_ai_output' AND operation = 'chat_json'")

    script = [{"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "run_sql", "arguments": "{broken json"}}]},
              {"content": "I could not run that query."}]
    seen = []

    def fake_chat(messages, tools=None, **kw):
        seen.append(1)
        return script[len(seen) - 1]
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    r = client.post("/chat", headers=user_headers, json={"question": "revenue 2011?", "session_id": "fi-s06"})
    fi.attempts(good["attempts"])
    fi.actual(f"re-ask: valid after {good['attempts']} attempts; hopeless output -> {type(ei.value).__name__} after 3 model calls; "
              f"{len(events)} invalid_ai_output events (retryable={events[0]['retryable'] if events else None}); malformed tool args -> /chat HTTP {r.status_code} status={r.json().get('status')}")
    assert good["data"] == {"answer": 42} and good["attempts"] == 3
    assert events and all(e["injected"] for e in events)
    assert r.status_code == 200 and r.json()["status"] in ("ok", "no_sql")


# =================================================================== S07
def test_s07_missing_ml_model(client, api500, user_headers, tmp_path, monkeypatch, fi):
    """Expected: a missing model artifact gives a controlled 503 'prediction_unavailable' (no invented prediction, not retried,
    no stack trace); the same request works again once the artifact is back."""
    from app.core.config import get_settings
    ok_before = api500.post("/predict/forecast", headers=user_headers, json={"target": "revenue", "horizon_days": 7})
    monkeypatch.setattr(get_settings(), "model_dir", tmp_path)
    r = api500.post("/predict/forecast", headers=user_headers, json={"target": "revenue", "horizon_days": 7})
    monkeypatch.undo()
    ev = _q("SELECT category, retryable FROM app.error_events WHERE error_id = %s", (r.json().get("error_id"),))
    ok_after = api500.post("/predict/forecast", headers=user_headers, json={"target": "revenue", "horizon_days": 7})
    fi.actual(f"with artifacts: {ok_before.status_code}; model dir empty: HTTP {r.status_code} body keys {sorted(r.json())} code={r.json().get('code') or r.json().get('status')}; "
              f"event category={ev['category'] if ev else None}; after restore {ok_after.status_code}")
    assert ok_before.status_code == 200 and ok_after.status_code == 200
    assert r.status_code == 503 and "prediction_unavailable" in r.text and "Traceback" not in r.text
    if ev:
        assert ev["category"] == "missing_data" and ev["retryable"] is False


# =================================================================== S08
def test_s08_invalid_prediction_input(client, user_headers, fi):
    """Expected: invalid prediction input is rejected with 422 before any model runs; the validation error is not retryable
    (schema_change) and creates no error event."""
    from app.services.reliability.classifier import classify
    n0 = _q("SELECT count(*) AS n FROM app.error_events")["n"]
    bad = [client.post("/predict/forecast", headers=user_headers, json={"target": "bogus", "horizon_days": 7}),
           client.post("/predict/forecast", headers=user_headers, json={"target": "revenue", "horizon_days": 9999}),
           client.post("/predict/forecast", headers=user_headers, json={"target": "revenue", "horizon_days": "abc"}),
           client.post("/predict/churn", headers=user_headers, json={"top_n": 0})]
    n1 = _q("SELECT count(*) AS n FROM app.error_events")["n"]
    cl = classify(status=422)
    fi.attempts(1)
    fi.actual(f"statuses {[b.status_code for b in bad]}; classification of 422 = {cl.code} retryable={cl.retryable}; error events created: {n1 - n0}")
    assert [b.status_code for b in bad] == [422] * 4
    assert (cl.code, cl.retryable) == ("schema_change", False) and n1 == n0
    assert not any("Traceback" in b.text for b in bad)


# =================================================================== S09
def test_s09_training_failure(client, user_headers, monkeypatch, fi):
    """Expected: a failing training job is contained (status error, lock released, API and existing artifacts untouched); the model
    guard records it as ml_training, not retryable, in model_failures with secrets redacted."""
    import app.ml.pipeline as pipeline
    from app.core.config import get_settings
    from app.routers import insights
    from app.services.reliability.recovery import guard_model
    from app.services.reliability.retry import execute
    art = {p.name: p.stat().st_mtime_ns for p in Path(get_settings().model_dir).glob("*.json")}

    def boom(*a, **k):
        raise RuntimeError("training exploded: out of memory")
    monkeypatch.setattr(pipeline, "train_all", boom)
    r = client.post("/ml/retrain", headers=user_headers)
    st = client.get("/ml/retrain/status", headers=user_headers).json()
    models_ok = client.get("/ml/models", headers=user_headers).status_code

    def guarded():
        with guard_model("churn", "training", version="v-fi", correlation_id="cor_fi_s09"):
            raise RuntimeError("training failed password=hunter2 token=abc")
    res = execute(guarded, service="ml_api", operation="fi.s09", record=False)
    mf = _q("SELECT kind, message FROM app.model_failures WHERE model_name = 'churn' AND correlation_id = 'cor_fi_s09'")
    ev = _q("SELECT category, retryable FROM app.error_events WHERE correlation_id = 'cor_fi_s09'")
    art_after = {p.name: p.stat().st_mtime_ns for p in Path(get_settings().model_dir).glob("*.json")}
    fi.attempts(res.attempts)
    fi.actual(f"/ml/retrain -> {r.json().get('status')}; job state={st['last']['status']}, running={st['running']}; /ml/models {models_ok}; "
              f"guard: model_failures kind={mf['kind'] if mf else None}, event category={ev['category'] if ev else None}, attempts={res.attempts}; artifacts unchanged={art == art_after}")
    assert r.json()["status"] == "started" and st["last"]["status"] == "error" and st["running"] is False
    assert models_ok == 200 and art == art_after
    assert mf and mf["kind"] == "training" and "hunter2" not in mf["message"]
    assert ev["category"] == "ml_training" and ev["retryable"] is False and res.attempts == 1
    assert insights._retrain_state["running"] is False


# =================================================================== S10
@needs_data_upload
def test_s10_duplicate_ingestion(client, user_headers, fi):
    """Expected: uploading the same file twice never double-loads: no write to core tables without an approved batch, the second upload
    is reported as duplicate, no 5xx."""
    csv = ("Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country\n"
           "FIDUP1,85123A,WHITE HANGING HEART T-LIGHT HOLDER,6,2011-12-09 10:00:00,2.55,99999,United Kingdom\n"
           "FIDUP1,71053,WHITE METAL LANTERN,6,2011-12-09 10:00:00,3.39,99999,United Kingdom\n").encode()
    before = _core_lines()
    r1 = client.post("/data/upload", headers=user_headers, files={"file": ("fi_dup.csv", csv, "text/csv")})
    r2 = client.post("/data/upload", headers=user_headers, files={"file": ("fi_dup.csv", csv, "text/csv")})
    after = _core_lines()
    fi.actual(f"upload 1 -> {r1.status_code}, upload 2 -> {r2.status_code} ({r2.text[:120]}); invoice_lines {before} -> {after}")
    assert r1.status_code < 500 and r2.status_code < 500 and before == after
    assert "duplicate" in r2.text.lower() or r2.status_code == 409


# =================================================================== S11
@needs_data_upload
def test_s11_corrupted_csv(client, user_headers, fi):
    """Expected: a corrupted CSV (binary garbage, ragged rows, invalid UTF-8) is rejected or quarantined with a clear message: no 5xx,
    no stack trace, no write to core tables."""
    cases = {"binary": b"\x00\x01\xff\xfe garbage \x00" * 50,
             "ragged": b"Invoice,StockCode,Quantity\n1,2\n3,4,5,6,7\n\"unterminated,1,1\n",
             "bad_utf8": "Invoice,Description\n1,caf\xe9\n".encode("latin-1") + b"\xc3\x28",
             "empty": b""}
    before = _core_lines()
    got = {}
    for name, body in cases.items():
        r = client.post("/data/upload", headers=user_headers, files={"file": (f"fi_{name}.csv", body, "text/csv")})
        got[name] = (r.status_code, "Traceback" in r.text, r.text[:90])
    fi.actual(f"statuses { {k: v[0] for k, v in got.items()} }; invoice_lines {before} -> {_core_lines()}; 5xx bodies: "
              f"{ {k: v[2] for k, v in got.items() if v[0] >= 500} }")
    assert _core_lines() == before
    assert all(v[0] < 500 and not v[1] for v in got.values()), got


# =================================================================== S12
def test_s12_slack_failure(monkeypatch, transport, clock, fi):
    """Expected: Slack 5xx is retried per policy (jittered waits), the breaker opens, the message is dead-lettered as retry-eligible with a
    notification_failures row; while OPEN further sends make no HTTP call and are parked immediately."""
    from app.services.reliability import notify
    from app.services.reliability.circuit import get_breaker
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T0000/B0000/XXXXXXXXXXXX")
    calls = {"n": 0}

    def down(req):
        calls["n"] += 1
        return httpx.Response(500, text="slack down")
    transport(down)
    r = notify.send_slack("Daily report ready for ceo@corp.com", idempotency_key="fi-s12-" + uuid.uuid4().hex[:6])
    first_calls = calls["n"]
    st = get_breaker("slack").state
    r2 = notify.send_slack("second message", idempotency_key="fi-s12b-" + uuid.uuid4().hex[:6])
    nf = _q("SELECT count(*) AS n, min(status) AS s FROM app.notification_failures WHERE channel = 'slack' AND correlation_id = %s", (r["correlation_id"],))
    d = _q("SELECT retry_eligible, payload FROM app.dead_letter_queue WHERE dlq_id = %s", (r["dlq_id"],))
    fi.attempts(r["attempts"])
    fi.actual(f"{first_calls} HTTP calls, waits {r['waits']} s -> {r['status']} (reason {r['reason']}); breaker={st}; DLQ eligible={d['retry_eligible']}; "
              f"notification_failures={nf['n']}; send while OPEN -> {calls['n'] - first_calls} calls, {r2['status']}")
    assert r["sent"] is False and r["status"] == "dead_lettered" and first_calls >= 5 and len(r["waits"]) >= 4
    assert st == "OPEN" and d["retry_eligible"] is True and nf["n"] == 1
    assert "ceo@corp.com" not in str(d["payload"])
    assert r2["status"] == "dead_lettered" and calls["n"] == first_calls and r2["reason"] == "circuit_open"


# =================================================================== S13
def test_s13_gmail_failure(monkeypatch, transport, clock, fi):
    """Expected: Gmail 401 (auth) is NOT retried (1 attempt, no wait), is dead-lettered as not retry-eligible and does not trip the breaker;
    a Gmail 503 burst, in contrast, is retried."""
    from app.services.reliability import notify
    from app.services.reliability.circuit import get_breaker
    monkeypatch.setenv("GMAIL_ACCESS_TOKEN", "ya29.fi_test_token_0000000000")
    calls = {"n": 0}

    def unauthorized(req):
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "invalid credentials ya29.fi_test_token_0000000000"}})
    transport(unauthorized)
    r = notify.send_gmail("boss@corp.com", "Alert", "body", idempotency_key="fi-s13-" + uuid.uuid4().hex[:6])
    d = _q("SELECT retry_eligible, error_code FROM app.dead_letter_queue WHERE dlq_id = %s", (r["dlq_id"],))
    breaker = get_breaker("gmail").state
    sleeps_auth = list(clock.sleeps)
    calls["n"] = 0
    transport(lambda req: (calls.__setitem__("n", calls["n"] + 1), httpx.Response(503, text="backend error"))[1])
    r5 = notify.send_gmail("boss@corp.com", "Alert", "body", idempotency_key="fi-s13b-" + uuid.uuid4().hex[:6])
    fi.attempts(r["attempts"])
    fi.actual(f"401 -> {r['attempts']} attempt, waits {sleeps_auth}, DLQ code={d['error_code']} eligible={d['retry_eligible']}, breaker={breaker}; "
              f"503 burst -> {calls['n']} calls, {r5['status']}")
    assert r["attempts"] == 1 and sleeps_auth == [] and d["error_code"] == "api_auth" and d["retry_eligible"] is False and breaker == "CLOSED"
    assert r5["attempts"] >= 5 and r5["status"] == "dead_lettered"


# =================================================================== S14
def test_s14_webhook_timeout(transport, clock, fi):
    """Expected: an n8n webhook that times out is retried with jittered backoff, then dead-lettered; a repeat of the same call
    (n8n retrying with the same idempotency key) does not create a second DLQ entry."""
    from app.core import db
    from app.services.reliability import notify
    url = "https://n8n.example.invalid/webhook/fi-test"
    calls = {"n": 0}

    def hang(req):
        calls["n"] += 1
        raise httpx.ReadTimeout("read timed out", request=req)
    transport(hang)
    key = "fi-s14-" + uuid.uuid4().hex[:6]
    r = notify.send_webhook(url, {"event": "report"}, idempotency_key=key)
    first = calls["n"]
    from app.services.reliability.circuit import get_breaker
    get_breaker("n8n").reset("fi")
    r2 = notify.send_webhook(url, {"event": "report"}, idempotency_key=key)
    n = db.fetch_one("SELECT count(*) AS n FROM app.dead_letter_queue WHERE idempotency_key = %s", (key,))["n"]
    fi.attempts(r["attempts"])
    fi.actual(f"{first} HTTP calls, waits {r['waits']} s, error_code={r['error_code']}, status={r['status']}; same idempotency key again -> same dlq_id={r2['dlq_id'] == r['dlq_id']}, rows={n}")
    assert r["status"] == "dead_lettered" and r["error_code"] == "webhook" and first >= 5
    assert all(4 <= w <= 150 for w in r["waits"]) and n == 1 and r2["dlq_id"] == r["dlq_id"]


# =================================================================== S15
def test_s15_business_action_failure(client, clock, fi):
    """Expected: a business action hitting a transient DB fault is retried and succeeds exactly once; one that keeps failing is
    dead-lettered, escalated, and leaves business tables untouched."""
    from app.core import db
    from app.services.reliability.recovery import run_action
    before = _core_lines()
    n = {"i": 0}

    def flaky():
        n["i"] += 1
        if n["i"] < 3:
            raise psycopg.OperationalError("connection refused")
        return {"targets": 12}
    ok = run_action(name="fi.create_retention_list", idempotency_key="fi-s15-a-" + uuid.uuid4().hex[:6], fn=flaky, service="workflow", clock=clock)
    again = run_action(name="fi.create_retention_list", idempotency_key="fi-s15-a2-" + uuid.uuid4().hex[:6], fn=flaky, service="workflow", clock=clock)  # new key: runs again
    always = {"i": 0}

    def broken():
        always["i"] += 1
        raise psycopg.OperationalError("server closed the connection")
    key = "fi-s15-b-" + uuid.uuid4().hex[:6]
    bad = run_action(name="fi.notify_manager", idempotency_key=key, fn=broken, service="workflow", clock=clock, payload={"incident": 7})
    esc = _q("SELECT level FROM app.incident_escalations WHERE correlation_id = %s", (bad["correlation_id"],))
    d = _q("SELECT status, retry_eligible, payload FROM app.dead_letter_queue WHERE dlq_id = %s", (bad["dlq_id"],))
    fi.attempts(bad["attempts"])
    fi.actual(f"flaky action -> {ok['status']} after {ok['attempts']} attempts (fn executed {n['i']} times in total across both runs); failing action -> {bad['status']} after "
              f"{bad['attempts']} attempts, DLQ eligible={d['retry_eligible']}, escalation level={esc['level'] if esc else None}; invoice_lines {before} -> {_core_lines()}")
    assert ok["status"] == "succeeded" and ok["attempts"] == 3 and ok["result"] == {"targets": 12} and again["status"] == "succeeded"
    assert bad["status"] == "failed" and bad["attempts"] == 6 == always["i"] and d["status"] == "pending" and d["retry_eligible"] is True
    assert esc and esc["level"] >= 1 and _core_lines() == before
    assert db.fetch_one("SELECT count(*) AS n FROM app.error_events WHERE correlation_id = %s AND status = 'dead_lettered'", (bad["correlation_id"],))["n"] == 1


# =================================================================== S16
@needs_approvals
def test_s16_duplicate_approval(client, user_headers, role_headers, fi):
    """Expected: the requester cannot approve their own request; a manager approving the same request twice is idempotent (second call
    reported as duplicate, never 5xx), exactly one decision row exists and the incident moves to approved once. The test creates its own
    incident, strategy and approval and deletes them afterwards."""
    from app.core import db
    mgr = role_headers["manager"]
    key = "fi-s16-" + uuid.uuid4().hex[:8]
    inc = client.post("/incidents", headers=user_headers, json={"incident_type": "churn_risk", "title": "fault-injection duplicate approval",
                                                               "severity": "low", "dedup_key": key})
    assert inc.status_code in (200, 201), inc.text
    iid = inc.json()["incident"]["incident_id"]
    try:
        strat = client.post(f"/incidents/{iid}/strategies/generate", headers=user_headers)
        assert strat.status_code == 200, strat.text
        sid = strat.json()["items"][0]["strategy_id"]
        ap = client.post("/approvals", headers=user_headers, json={"incident_id": iid, "strategy_id": sid, "idempotency_key": key})
        assert ap.status_code in (200, 201), ap.text
        aid = ap.json()["approval"]["approval_id"]
        own = client.post(f"/approvals/{aid}/decide", headers=user_headers, json={"decision": "approve"})
        body = {"decision": "approve", "comment": "fault-injection duplicate approval"}
        r1 = client.post(f"/approvals/{aid}/decide", headers=mgr, json=body)
        r2 = client.post(f"/approvals/{aid}/decide", headers=mgr, json=body)
        rej = client.post(f"/approvals/{aid}/decide", headers=mgr, json={"decision": "reject"})
        n = db.fetch_one("SELECT count(*) AS n FROM app.decisions WHERE approval_id = %s", (aid,))["n"]
        status = db.fetch_one("SELECT status FROM app.approval_requests WHERE approval_id = %s", (aid,))["status"]
        fi.attempts(2)
        fi.actual(f"self-approval -> {own.status_code}; manager approve -> {r1.status_code} applied={r1.json().get('applied')}; duplicate approve -> "
                  f"{r2.status_code} applied={r2.json().get('applied')} duplicate={r2.json().get('duplicate')}; conflicting reject -> {rej.status_code}; "
                  f"decision rows={n}; approval status={status}")
        assert own.status_code == 403
        assert r1.status_code == 200 and r1.json()["applied"] is True
        assert r2.status_code == 200 and r2.json()["applied"] is False and r2.json()["duplicate"] is True
        assert rej.status_code == 409 and n == 1 and status == "approved"
    finally:
        db.execute("DELETE FROM app.business_incidents WHERE incident_id = %s", (iid,))      # cascades to strategies, approvals, decisions, events


# =================================================================== S17
def test_s17_restart_mid_execution(client, user_headers, clock, fi):
    """Expected: a process killed mid-execution leaves a 'started' marker. After the restart the action is NOT re-executed: it is parked
    with state unknown (not retry-eligible, escalated at level 2); an admin cannot retry it, but can resolve it manually (audited)."""
    from app.services.reliability import circuit
    from app.services.reliability.errors import ProcessKilled
    from app.services.reliability.recovery import run_action
    key = "fi-s17-" + uuid.uuid4().hex[:6]
    steps = {"done": [], "reruns": 0}

    def execution():
        steps["done"].append("step1: reserve")
        raise ProcessKilled()                        # the process dies before step 2: BaseException, nothing can catch it
    with pytest.raises(ProcessKilled):
        run_action(name="fi.execute_strategy", idempotency_key=key, fn=execution, service="workflow", clock=clock, payload={"incident": 3})
    marker = _q("SELECT status FROM app.recovery_actions WHERE action = 'exec:fi.execute_strategy' AND details->>'idempotency_key' = %s ORDER BY action_id DESC LIMIT 1", (key,))
    circuit.reset_registry()                         # "restart": in-memory state gone, database state remains

    def again():
        steps["reruns"] += 1
        return "must not run"
    r = run_action(name="fi.execute_strategy", idempotency_key=key, fn=again, service="workflow", clock=clock, payload={"incident": 3})
    d = _q("SELECT retry_eligible, status, payload FROM app.dead_letter_queue WHERE dlq_id = %s", (r["dlq_id"],))
    esc = _q("SELECT level FROM app.incident_escalations WHERE correlation_id = %s", (r["correlation_id"],))
    retry = client.post(f"/dlq/{r['dlq_id']}/retry", headers=user_headers)
    resolve = client.post(f"/dlq/{r['dlq_id']}/resolve", headers=user_headers, json={"note": "checked by hand: step 1 was applied, step 2 was not"})
    aud = _q("SELECT count(*) AS n FROM app.recovery_audit_logs WHERE target_id = %s AND action IN ('dlq_retry', 'dlq_resolved')", (str(r["dlq_id"]),))
    fi.attempts(1)
    fi.actual(f"after kill: marker={marker['status']}; restart -> {r['status']}, re-executions={steps['reruns']}, DLQ eligible={d['retry_eligible']}, "
              f"escalation level={esc['level'] if esc else None}; admin retry -> {retry.status_code}, resolve -> {resolve.status_code}, audit rows={aud['n']}")
    assert marker["status"] == "started" and r["status"] == "unknown_state" and r["executed"] is False and steps["reruns"] == 0
    assert d["retry_eligible"] is False and d["payload"]["state"] == "unknown" and esc["level"] == 2
    assert retry.status_code == 409 and resolve.status_code == 200 and aud["n"] == 2


# =================================================================== S18
def test_s18_transaction_failure(clock, fi):
    """Expected: a multi-statement transaction that fails half-way is rolled back completely (no partial rows), classified
    duplicate_data (not retried); through run_action it is dead-lettered once."""
    from app.core import db
    from app.services.reliability.recovery import run_action
    marker = "fi-s18-" + uuid.uuid4().hex[:6]
    key = "fi-s18-key-" + uuid.uuid4().hex[:6]
    db.execute("INSERT INTO app.dead_letter_queue (correlation_id, service, operation, error_code, idempotency_key) VALUES ('c','x','pre','unknown',%s)", (key,))

    def two_step_tx():
        with db.app_conn() as conn, conn.transaction():
            conn.execute("INSERT INTO app.recovery_audit_logs (actor, action, target_type, target_id) VALUES (%s, 'fi_tx_step1', 't', %s)", (marker, marker))
            conn.execute("INSERT INTO app.dead_letter_queue (correlation_id, service, operation, error_code, idempotency_key) VALUES ('c','x','fi_tx','unknown',%s)", (key,))
    r = run_action(name="fi.two_step_tx", idempotency_key="fi-s18-act-" + uuid.uuid4().hex[:6], fn=two_step_tx, service="workflow", clock=clock)
    partial = _q("SELECT count(*) AS n FROM app.recovery_audit_logs WHERE actor = %s", (marker,))["n"]
    dups = _q("SELECT count(*) AS n FROM app.dead_letter_queue WHERE idempotency_key = %s AND operation = 'fi_tx'", (key,))["n"]
    fi.attempts(r["attempts"])
    fi.actual(f"{r['status']} after {r['attempts']} attempt (error_code={r['error_code']}); partial rows left by step 1: {partial}; second-step rows: {dups}; "
              f"DLQ retry-eligible={r['retry_eligible']}")
    assert r["status"] == "failed" and r["error_code"] == "duplicate_data" and r["attempts"] == 1 and r["retry_eligible"] is False
    assert partial == 0 and dups == 0


# =================================================================== S19
def test_s19_circuit_breaker(client, user_headers, transport, clock, fi):
    """Expected: 5 consecutive failures open the breaker; while OPEN calls are short-circuited (no HTTP call); the OPEN state survives a
    restart; after the cool-down one probe is allowed (HALF_OPEN): a failed probe re-opens, a successful probe closes."""
    from app.services.reliability import circuit
    from app.services.reliability.retry import RetryPolicy, execute
    state = {"up": False, "calls": 0}

    def svc(req):
        state["calls"] += 1
        return httpx.Response(200, json={"ok": True}) if state["up"] else httpx.Response(500, text="boom")
    transport(svc)
    from app.services.reliability.http import client as hc

    def call():
        hc().get("https://quickchart.example.invalid/chart").raise_for_status()
    br = circuit.get_breaker("quickchart")
    for _ in range(5):
        execute(call, service="quickchart", operation="fi.s19", breaker=br, clock=clock, record=False)
    # retries inside execute() add calls; what matters is the state and that OPEN stops calls
    opened = br.state
    n_open = state["calls"]
    blocked = execute(call, service="quickchart", operation="fi.s19", breaker=br, clock=clock, record=False)
    api_state = next(c["state"] for c in client.get("/circuits", headers=user_headers).json()["circuits"] if c["service"] == "quickchart")
    circuit.reset_registry()                                       # restart
    restored = circuit.get_breaker("quickchart")
    restored_state = restored.state
    clock.advance(restored.cooldown_s + 1)
    probe_fail = execute(call, service="quickchart", operation="fi.s19", breaker=restored, clock=clock, record=False, policy=RetryPolicy(max_retries=0))
    reopened = restored.state
    clock.advance(restored.cooldown_s + 1)
    state["up"] = True
    probe_ok = execute(call, service="quickchart", operation="fi.s19", breaker=restored, clock=clock, record=False)
    fi.attempts(n_open)
    fi.actual(f"after failures: {opened} ({n_open} HTTP calls); call while OPEN -> reason={blocked.reason}, extra calls={state['calls'] - n_open}; /circuits says {api_state}; "
              f"after restart: {restored_state}; failed probe -> {reopened}; successful probe -> {restored.state}")
    assert opened == "OPEN" and blocked.reason == "circuit_open" and api_state == "OPEN" and restored_state == "OPEN"
    assert probe_fail.ok is False and reopened == "OPEN" and probe_ok.ok and restored.state == "CLOSED"


# =================================================================== S20
def test_s20_dlq_recovery(client, user_headers, monkeypatch, transport, clock, fi):
    """Expected: a message parked in the DLQ during a Slack outage is delivered by an admin retry once Slack is back (payload redacted),
    the entry becomes 'retried' and its error event 'recovered'; a second retry is refused (409)."""
    from app.services.reliability import notify
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T0000/B0000/XXXXXXXXXXXX")
    delivered = []
    up = {"v": False}

    def slack(req):
        if not up["v"]:
            return httpx.Response(503, text="down")
        delivered.append(req.content.decode())
        return httpx.Response(200, text="ok")
    transport(slack)
    r = notify.send_slack("Weekly report for ceo@corp.com is ready", idempotency_key="fi-s20-" + uuid.uuid4().hex[:6])
    dlq_id = r["dlq_id"]
    up["v"] = True
    ret = client.post(f"/dlq/{dlq_id}/retry", headers=user_headers)
    again = client.post(f"/dlq/{dlq_id}/retry", headers=user_headers)
    ev = _q("SELECT status FROM app.error_events WHERE error_id = %s", (r["error_id"],))
    fi.attempts(r["attempts"])
    fi.actual(f"outage -> {r['status']} (DLQ {dlq_id}); after recovery admin retry -> {ret.status_code} status={ret.json().get('status')}; delivered {len(delivered)} message(s) "
              f"(redacted={'[REDACTED-EMAIL]' in ''.join(delivered)}); second retry -> {again.status_code}; error event status={ev['status']}")
    assert r["status"] == "dead_lettered" and ret.status_code == 200 and ret.json()["status"] == "retried"
    assert len(delivered) == 1 and "ceo@corp.com" not in delivered[0] and "[REDACTED-EMAIL]" in delivered[0]
    assert again.status_code == 409 and ev["status"] == "recovered"


# =================================================================== S21
@needs_models
def test_s21_model_rollback(client, user_headers, role_headers, fi):
    """Expected: rollback is admin-only; with a single version it is refused (409) and the active version is unchanged; with a previous verified
    version it switches the active version, predictions keep working, and the original active version is restored afterwards. The test adds a
    clone of the active version (same verified artifact) as the 'previous' version and removes it again."""
    from app.core import db
    from app.ml import registry
    name = "churn"
    snap = db.fetch_all("SELECT * FROM app.model_versions WHERE model_name = %s ORDER BY version", (name,))
    active0 = next(r for r in snap if r["status"] == "active")
    viewer = client.post(f"/models/{name}/rollback", headers=role_headers["viewer"])
    single = client.post(f"/models/{name}/rollback", headers=user_headers) if len(snap) == 1 else None
    clone_v = max(r["version"] for r in snap) + 1
    try:
        db.execute("""INSERT INTO app.model_versions (model_name, version, artifact_version, artifact_path, artifact_sha256, features, trained_at,
                          data_window, metrics, validation_metric, validation_value, higher_is_better, status, extra, created_by, promoted_at, retired_at)
                      SELECT model_name, %s, artifact_version, artifact_path, artifact_sha256, features, trained_at, data_window, metrics,
                             validation_metric, validation_value, higher_is_better, 'retired', extra, 'fault-injection',
                             now() - interval '1 day', now() - interval '12 hours'
                      FROM app.model_versions WHERE model_name = %s AND version = %s""", (clone_v, name, active0["version"]))
        r = client.post(f"/models/{name}/rollback", headers=user_headers)
        now_active = db.fetch_one("SELECT version FROM app.model_versions WHERE model_name = %s AND status = 'active'", (name,))["version"]
        pred = client.post("/predict/churn", headers=user_headers, json={"top_n": 3})
        listing = client.get(f"/models/{name}/versions", headers=user_headers)
        fi.attempts(1)
        fi.actual(f"viewer rollback -> {viewer.status_code}; single-version rollback -> {single.status_code if single is not None else 'n/a'}; with a verified previous "
                  f"version: {r.status_code} {r.json() if r.status_code == 200 else r.text[:100]}; active v{active0['version']} -> v{now_active}; churn predictions {pred.status_code}; "
                  f"versions listing {listing.status_code}")
        assert viewer.status_code in (401, 403)
        if single is not None:
            assert single.status_code == 409
        assert r.status_code == 200 and r.json()["rolled_back"] is True and now_active == clone_v
        assert pred.status_code == 200 and listing.status_code == 200
    finally:
        db.execute("DELETE FROM app.model_versions WHERE model_name = %s AND version = %s", (name, clone_v))
        db.execute("DELETE FROM app.model_evaluations WHERE model_name = %s AND version = %s AND created_by = (SELECT 'pytest_admin') AND kind = 'rollback'", (name, clone_v))
        db.execute("UPDATE app.model_versions SET status = 'retired' WHERE model_name = %s AND status = 'active'", (name,))
        for row in snap:
            db.execute("UPDATE app.model_versions SET status = %s, promoted_at = %s, retired_at = %s, extra = %s WHERE model_name = %s AND version = %s",
                       (row["status"], row["promoted_at"], row["retired_at"], __import__("psycopg").types.json.Jsonb(row["extra"]), name, row["version"]))
        registry._sync_live(name, active0)
        registry._served.pop(name, None)
    restored = db.fetch_one("SELECT version FROM app.model_versions WHERE model_name = %s AND status = 'active'", (name,))["version"]
    assert restored == active0["version"]


# =================================================================== S22
def test_s22_unauthorized_retry(client, user_headers, role_headers, fi):
    """Expected: DLQ retry / resolve / archive and circuit reset are admin-only: no token 401, forged token 401, viewer/analyst/manager 403;
    the entry stays pending and every denial is written to the recovery audit log."""
    from app.services.reliability import dlq, store
    cid = store.new_correlation_id()
    e = dlq.enqueue(service="slack", operation="slack.send", payload={"text": "x"}, error_code="notification", correlation_id=cid,
                    idempotency_key="fi-s22-" + cid)
    path = f"/dlq/{e['dlq_id']}"
    codes = {"anonymous": client.post(f"{path}/retry").status_code,
             "forged": client.post(f"{path}/retry", headers={"Authorization": "Bearer not.a.jwt"}).status_code}
    for role in ("viewer", "analyst", "manager"):
        codes[role] = [client.post(f"{path}/{a}", headers=role_headers[role]).status_code for a in ("retry", "resolve", "archive")]
    circuit = client.post("/circuits/slack/reset", headers=role_headers["manager"]).status_code
    row = dlq.get(e["dlq_id"])
    denied = _q("SELECT count(*) AS n, count(DISTINCT actor) AS actors FROM app.recovery_audit_logs WHERE outcome = 'denied' AND target_id = %s", (path + "/retry",))
    fi.attempts(1)
    fi.actual(f"{codes}; circuit reset by manager -> {circuit}; entry status after attempts: {row['status']}; denied audit rows={denied['n']} from {denied['actors']} actor(s)")
    assert codes["anonymous"] == 401 and codes["forged"] == 401
    assert all(c == [403, 403, 403] for k, c in codes.items() if k in ("viewer", "analyst", "manager")) and circuit == 403
    assert row["status"] == "pending" and denied["n"] >= 3 and denied["actors"] >= 3


# =================================================================== S23
def test_s23_unknown_action_state(client, user_headers, clock, fi):
    """Expected: an action that timed out after it was sent (state unknown) is never retried automatically: 1 attempt, no wait, parked as
    not retry-eligible, escalated; calling it again with the same key does not execute it; admin retry is refused (409)."""
    from app.services.reliability.errors import UnknownState
    from app.services.reliability.recovery import run_action
    key = "fi-s23-" + uuid.uuid4().hex[:6]
    n = {"i": 0}

    def send_and_time_out():
        n["i"] += 1
        raise UnknownState("request sent, connection dropped before the answer")
    r = run_action(name="fi.create_pricing_record", idempotency_key=key, fn=send_and_time_out, service="workflow", clock=clock)
    r2 = run_action(name="fi.create_pricing_record", idempotency_key=key, fn=send_and_time_out, service="workflow", clock=clock)
    d = _q("SELECT retry_eligible FROM app.dead_letter_queue WHERE dlq_id = %s", (r["dlq_id"],))
    esc = _q("SELECT level FROM app.incident_escalations WHERE correlation_id = %s", (r["correlation_id"],))
    retry = client.post(f"/dlq/{r['dlq_id']}/retry", headers=user_headers)
    fi.attempts(r["attempts"])
    fi.actual(f"status={r['status']}, executions of the action={n['i']}, waits={clock.sleeps}; same key again -> {r2['status']} (executed={r2['executed']}); "
              f"DLQ eligible={d['retry_eligible']}, escalation level={esc['level'] if esc else None}; admin retry -> {retry.status_code}")
    assert r["status"] == "unknown_state" and n["i"] == 1 and clock.sleeps == [] and r["attempts"] == 1
    assert r2["status"] == "unknown_state" and r2["executed"] is False and d["retry_eligible"] is False and esc["level"] == 2 and retry.status_code == 409


# =================================================================== S24
def test_s24_sensitive_data_leakage(client, api500, user_headers, caplog, fi):
    """Expected: secrets and PII (DSN password, API keys, bearer/JWT, emails, phones) never appear in the HTTP error body, error_events,
    DLQ payloads, notification_failures, model_failures, recovery tables or the log output."""
    from app.core import db
    from app.main import app
    from app.services.reliability import dlq, store
    secrets = ["Sup3rS3cret!", "gsk_LEAKKEY1234567890abc", "AIzaSyLEAK0123456789abcdefghijklmn", "xoxb-111122223333-LEAKTOKEN",
               "ya29.LEAKOAUTHTOKEN1234567890", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJsZWFrIn0.LEAKSIG0123456", "leak.person@corp.com", "+44 7911 123456"]
    dirty = (f"db postgresql://insightflow_app:{secrets[0]}@10.0.0.5:5432/x ; key={secrets[1]} ; g={secrets[2]} ; slack {secrets[3]} ; "
             f"Authorization: Bearer {secrets[4]} ; jwt {secrets[5]} ; mail {secrets[6]} ; phone {secrets[7]} ; password={secrets[0]}")

    def boom():
        raise RuntimeError(dirty)
    app.add_api_route("/__fi/leak", boom, methods=["GET"])
    cid = "cor_fi_s24_" + uuid.uuid4().hex[:6]
    try:
        with caplog.at_level("DEBUG"):
            r = api500.get("/__fi/leak", headers={"X-Correlation-ID": cid})
            rep = client.post("/errors/report", headers=SERVICE, json={"message": dirty, "correlation_id": cid, "context": {"api_key": secrets[1], "note": dirty}})
            store.record_model_failure("churn", "inference", dirty, correlation_id=cid)
            store.record_notification_failure("slack", secrets[6], {"text": dirty, "token": secrets[3]}, 3, "failed", cid)
            dlq.enqueue(service="slack", operation="slack.send", payload={"text": dirty, "authorization": secrets[4]}, error_code="notification",
                        correlation_id=cid, idempotency_key="fi-s24-" + cid)
            store.record_recovery(cid, "fi", "failed", {"detail": dirty})
            store.record_escalation(cid, dirty)
    finally:
        app.router.routes[:] = [x for x in app.router.routes if getattr(x, "path", "") != "/__fi/leak"]
    blob = r.text + str(rep.json())
    for t in ("error_events", "recovery_actions", "dead_letter_queue", "notification_failures", "model_failures", "incident_escalations", "retry_attempts"):
        blob += str(db.fetch_all(f"SELECT t::text AS row FROM app.{t} t WHERE correlation_id = %s", (cid,)))
    logs = "\n".join(rec.getMessage() for rec in caplog.records)
    leaks_db = _has_leak(blob, *secrets)
    leaks_log = _has_leak(logs, *secrets)
    fi.actual(f"HTTP {r.status_code} generic body; leaked secrets in responses/tables: {leaks_db or 'none'}; in logs: {leaks_log or 'none'}; "
              f"{len(secrets)} distinct secrets/PII values probed across 7 tables + log output")
    assert r.status_code == 500 and r.json()["error_id"].startswith("err_")
    assert not leaks_db and not leaks_log
    assert logs.count("error_id=") >= 1


# =================================================================== S25
def test_s25_complete_recovery(client, api500, user_headers, llm_keys, monkeypatch, transport, clock, fi):
    """Expected: Groq, Slack and PostgreSQL fail in the same run; chat fails over to Gemini, the Slack message is parked, the DB blip gives
    a controlled 503. After healing: breakers close by themselves (half-open probe), the DLQ item is delivered by admin retry, nothing is left
    pending, metrics show the recovery, business data is unchanged."""
    from psycopg_pool import ConnectionPool
    from app.core import db
    from app.services import llm
    from app.services.reliability import circuit, health, notify
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T0000/B0000/XXXXXXXXXXXX")
    lines0 = _core_lines()
    healed = {"v": False}
    slack_got = []

    def world(req):
        h = req.url.host
        if "groq" in h:
            return httpx.Response(200, json={"choices": [{"message": {"content": "groq back"}}]}) if healed["v"] else httpx.Response(500, text="groq down")
        if "gemini" in h or "googleapis" in h:
            return _ok("gemini covered")
        if "slack" in h:
            if healed["v"]:
                slack_got.append(1)
                return httpx.Response(200, text="ok")
            return httpx.Response(503, text="slack down")
        return httpx.Response(200, json={"success": True})
    transport(world)
    # --- faults
    m1 = llm.chat([{"role": "user", "content": "status?"}])
    s1 = notify.send_slack("Recovery drill: Slack is down", idempotency_key="fi-s25-" + uuid.uuid4().hex[:6])
    dead = ConnectionPool("postgresql://x:y@127.0.0.1:1/none", min_size=1, open=False, timeout=0.3, kwargs={"autocommit": True, "connect_timeout": 1})
    dead.open(wait=False)
    real = db._pools["app"]
    db._pools["app"] = dead
    try:
        blip = api500.get("/history?limit=1", headers=SERVICE)
    finally:
        db._pools["app"] = real
        dead.close(timeout=0)
    during = {c["service"]: c["state"] for c in circuit.all_breakers()}
    # --- healing
    healed["v"] = True
    clock.advance(circuit.get_breaker("slack").cooldown_s + 1)
    probe = notify.send_slack("Recovery drill: Slack is back", idempotency_key="fi-s25b-" + uuid.uuid4().hex[:6])
    g = llm.chat([{"role": "user", "content": "status?"}])
    ret = client.post(f"/dlq/{s1['dlq_id']}/retry", headers=user_headers)
    health.clear_cache()
    hs = {x["service"]: x["status"] for x in client.get("/health/services?refresh=true", headers=user_headers).json()["services"]}
    after = {c["service"]: c["state"] for c in circuit.all_breakers()}
    pending = _q("SELECT count(*) AS n FROM app.dead_letter_queue WHERE correlation_id = %s AND status = 'pending'", (s1["correlation_id"],))["n"]
    met = client.get("/reliability/metrics?days=1&include_injected=true", headers=user_headers).json()
    dash = client.get("/dashboard/summary", headers=user_headers)
    fi.attempts(s1["attempts"])
    fi.actual(f"during faults: groq->{m1['_provider']}, slack {s1['status']}, DB blip HTTP {blip.status_code}, breakers slack={during['slack']} groq={during['groq']}; "
              f"after healing: groq answers via {g['_provider']}, slack probe sent={probe['sent']}, DLQ retry {ret.status_code}, pending DLQ={pending}, "
              f"breakers slack={after['slack']} groq={after['groq']}, postgres health={hs['postgres']}, metrics recovered={met['recovered']} rate={met['recovery_success_rate']}, "
              f"dashboard {dash.status_code}, invoice_lines {lines0} -> {_core_lines()}")
    assert m1["_provider"] == "gemini" and s1["status"] == "dead_lettered" and blip.status_code == 503
    assert during["slack"] == "OPEN" and during["groq"] in ("OPEN", "CLOSED")
    assert probe["sent"] is True and g["_provider"] == "groq" and ret.status_code == 200 and pending == 0
    assert after["slack"] == "CLOSED" and after["groq"] == "CLOSED" and hs["postgres"] == "healthy"
    assert met["recovered"] >= 1 and met["recovery_success_rate"] is not None and dash.status_code == 200 and _core_lines() == lines0
    assert slack_got
