"""Regression tests for the security-review fixes (service identity, ingestion races/zip bombs, redaction, guard, locks)."""
from __future__ import annotations

import asyncio
import io
import itertools
import random
import threading
import uuid
import zipfile

import pytest

from tests.conftest import SERVICE, needs_db

RUN = uuid.uuid4().hex[:8]
_n = itertools.count(1)
PASSWORD = "pytest-pass-123"
HEADER = "Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country"
SOURCE = "pytest review fixes"


def _login(client, username: str, role: str) -> dict:
    """Create/refresh the user and mint a token directly (the /auth/login rate limit is shared across the whole suite)."""
    from app.core import db
    from app.core.security import create_token, hash_password
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)
                  ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role""",
               (username, username, hash_password(PASSWORD), role))
    return {"Authorization": f"Bearer {create_token(username, role, username)}"}


@pytest.fixture(scope="module")
def users(client):
    return {"viewer": _login(client, "pytest_viewer", "viewer"), "analyst": _login(client, "pytest_analyst", "analyst"),
            "manager": _login(client, "pytest_manager", "manager"), "manager2": _login(client, "pytest_manager2", "manager")}


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    from app.core import db
    if db._pools.get("app"):
        db.execute("DELETE FROM app.ingest_batches WHERE source_name LIKE 'pytest%'")
        db.execute("DELETE FROM app.business_incidents WHERE dedup_key LIKE 'pytest:rf:%'")


def _svc(user: str | None = None) -> dict:
    return {**SERVICE, **({"X-User-Id": user} if user else {})}


# ------------------------------------------------------------------ 3. service identity
def _pending_request(client, requester: str | None, strategy_key="personal_outreach") -> tuple[dict, dict]:
    from app.core import db
    cust = [r["customer_id"] for r in db.fetch_all("SELECT customer_id FROM core.customers ORDER BY customer_id LIMIT 5")]
    k = f"{RUN}-{next(_n)}"
    r = client.post("/incidents", headers=_svc("pytest_analyst"), json={
        "incident_type": "churn_risk", "title": f"pytest rf {k}", "severity": "high", "impact_gbp": 1000.0,
        "dedup_key": f"pytest:rf:{k}", "evidence": {"target_customer_ids": cust}})
    assert r.status_code == 201, r.text
    inc = r.json()["incident"]
    g = client.post(f"/incidents/{inc['incident_id']}/strategies/generate", headers=_svc("pytest_analyst"))
    st = next(s for s in g.json()["items"] if s["strategy_key"] == strategy_key)
    ap = client.post("/approvals", headers=_svc(requester), json={"incident_id": inc["incident_id"], "strategy_id": st["strategy_id"],
                                                                    "idempotency_key": f"rf-ap-{k}"})
    assert ap.status_code == 201, ap.text
    return inc, ap.json()["approval"]


@needs_db
def test_service_request_without_known_user_is_recorded_as_service_n8n(client, users):
    inc, ap = _pending_request(client, None)
    assert ap["requested_by"] == "service:n8n"
    _, ap2 = _pending_request(client, "no-such-user-xyz")
    assert ap2["requested_by"] == "service:n8n"
    _, ap3 = _pending_request(client, "pytest_manager")
    assert ap3["requested_by"] == "pytest_manager"          # a known forwarded user is the requester


@needs_db
def test_service_decide_is_judged_by_forwarded_users_real_role(client, users):
    from app.core import db
    inc, ap = _pending_request(client, None)
    url, body = f"/approvals/{ap['approval_id']}/decide", {"decision": "approve"}
    assert client.post(url, headers=SERVICE, json=body).status_code == 403                          # no user forwarded ('n8n' does not exist)
    assert client.post(url, headers=_svc("slack:T1:U2"), json=body).status_code == 403              # unknown reviewer
    assert client.post(url, headers=_svc("pytest_viewer"), json=body).status_code == 403            # real user, too low
    assert client.post(url, headers=_svc("pytest_analyst"), json=body).status_code == 403
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "awaiting_approval"
    r = client.post(url, headers=_svc("pytest_manager2"), json=body)
    assert r.status_code == 200 and r.json()["applied"] is True
    d = db.fetch_one("SELECT decided_by, via FROM app.decisions WHERE approval_id = %s", (ap["approval_id"],))
    assert d == {"decided_by": "pytest_manager2", "via": "service"}
    ev = db.fetch_one("SELECT payload FROM app.incident_events WHERE incident_id = %s AND event_type = 'decision'", (inc["incident_id"],))
    assert ev["payload"]["via"] == "service"


@needs_db
def test_service_cannot_self_approve_on_forwarded_identity(client, users):
    _, ap = _pending_request(client, "pytest_manager")           # requested by the real user pytest_manager
    r = client.post(f"/approvals/{ap['approval_id']}/decide", headers=_svc("pytest_manager"), json={"decision": "approve"})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "self_approval"


@needs_db
def test_service_execute_needs_real_manager_and_records_via(client, users):
    from app.core import db
    inc, ap = _pending_request(client, None)
    assert client.post(f"/approvals/{ap['approval_id']}/decide", headers=_svc("pytest_manager"), json={"decision": "approve"}).status_code == 200
    body = {"approval_id": ap["approval_id"], "idempotency_key": f"rf-ex-{RUN}-{next(_n)}"}
    assert client.post("/executions", headers=SERVICE, json=body).status_code == 403
    assert client.post("/executions", headers=_svc("pytest_analyst"), json=body).status_code == 403
    r = client.post("/executions", headers=_svc("pytest_manager"), json=body)
    assert r.status_code == 201, r.text
    ev = db.fetch_all("SELECT payload FROM app.incident_events WHERE incident_id = %s AND event_type = 'execution' ORDER BY event_id", (inc["incident_id"],))
    assert ev[0]["payload"]["via"] == "service"


@needs_db
def test_service_closed_loop_needs_real_manager(client, users):
    assert client.post("/closed-loop/run", headers=SERVICE, json={}).status_code == 403
    assert client.post("/closed-loop/run", headers=_svc("pytest_analyst"), json={}).status_code == 403


# ------------------------------------------------------------------ 11. lock order
@needs_db
def test_decide_and_execute_lock_incident_before_approval(client, users, monkeypatch):
    from app.services.decisions import lifecycle
    seen: list[str] = []
    real = lifecycle._one

    def spy(conn, sql, params=None):
        seen.append(" ".join(sql.split()))
        return real(conn, sql, params)
    _, ap = _pending_request(client, "pytest_manager")
    monkeypatch.setattr(lifecycle, "_one", spy)
    lifecycle.decide(ap["approval_id"], "approve", actor="pytest_manager2", role="manager")
    i_inc = next(i for i, s in enumerate(seen) if "business_incidents" in s and "FOR UPDATE" in s)
    i_app = next(i for i, s in enumerate(seen) if "approval_requests" in s and "FOR UPDATE" in s)
    assert i_inc < i_app
    seen.clear()
    lifecycle.execute(ap["approval_id"], f"rf-lock-{RUN}", "pytest_manager2")
    i_inc = next(i for i, s in enumerate(seen) if "business_incidents" in s and "FOR UPDATE" in s)
    i_app = next(i for i, s in enumerate(seen) if "approval_requests" in s and "FOR UPDATE" in s)
    assert i_inc < i_app


# ------------------------------------------------------------------ ingestion helpers
def _csv(rows: list[str]) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


def _row(inv: int, code="85123A", qty=6) -> str:
    return f"{inv},{code},HEART,{qty},2011-06-01 10:00:00,2.55,17850,United Kingdom"


def _xlsx(rows: list[list]) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ 1. upload off the event loop
@needs_db
def test_upload_runs_in_a_worker_thread_not_on_the_event_loop(client, users, monkeypatch):
    from app.services import ingestion
    info = {}

    def fake_upload(content, filename, source, actor):
        info["thread"] = threading.current_thread()
        try:
            asyncio.get_running_loop()
            info["on_loop"] = True
        except RuntimeError:
            info["on_loop"] = False
        return {"ok": True}
    monkeypatch.setattr(ingestion, "upload", fake_upload)
    r = client.post("/data/upload", headers=users["analyst"], files={"file": ("t.csv", b"x")}, data={"source_name": SOURCE})
    assert r.status_code == 201 and info["on_loop"] is False


# ------------------------------------------------------------------ 2. xlsx zip bomb
def test_xlsx_zip_bomb_total_size_rejected(monkeypatch):
    from app.services import ingestion
    monkeypatch.setattr(ingestion, "MAX_XLSX_UNCOMPRESSED", 1000)
    with pytest.raises(ingestion.IngestError) as e:
        ingestion.read_table(_xlsx([["a", "b"], [1, 2]]), "x.xlsx")
    assert e.value.status == 422 and "expands" in e.value.message


def test_xlsx_compression_ratio_rejected_before_parsing(monkeypatch):
    from app.services import ingestion
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"\0" * 5_000_000)          # ~5 MB of zeros compresses > 1000:1
    called = []
    monkeypatch.setattr(ingestion, "_read_xlsx", lambda c: called.append(1))
    with pytest.raises(ingestion.IngestError) as e:
        ingestion.read_table(buf.getvalue(), "bomb.xlsx")
    assert e.value.status == 422 and "ratio" in e.value.message and not called


def test_xlsx_reader_stops_at_max_rows(monkeypatch):
    from app.services import ingestion
    monkeypatch.setattr(ingestion, "MAX_ROWS", 5)
    df = ingestion.read_table(_xlsx([["h1", "h2"]] + [[i, i] for i in range(200)]), "big.xlsx")
    assert len(df) == 6                       # MAX_ROWS + 1: enough to detect "over the limit", nothing more is read


@needs_db
def test_xlsx_bomb_upload_returns_422(client, users):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"\0" * 5_000_000)
    r = client.post("/data/upload", headers=users["analyst"], files={"file": ("bomb.xlsx", buf.getvalue())}, data={"source_name": SOURCE})
    assert r.status_code == 422


# ------------------------------------------------------------------ 4. approve / reject / reprocess race
def _awaiting_batch(client, users) -> int:
    n = random.randint(900000, 999000)
    r = client.post("/data/upload", headers=users["analyst"], files={"file": ("t.csv", _csv([_row(n), _row(n + 1, "71053")]))},
                    data={"source_name": SOURCE})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "awaiting_approval"
    return r.json()["id"]


@needs_db
def test_concurrent_approve_and_reject_exactly_one_wins(client, users):
    from app.core import db
    from app.services import ingestion
    for _ in range(3):
        bid = _awaiting_batch(client, users)
        barrier, out = threading.Barrier(2), {}

        def run(name, fn):
            barrier.wait()
            try:
                out[name] = ("ok", fn())
            except ingestion.IngestError as exc:
                out[name] = ("err", exc.status)
        ts = [threading.Thread(target=run, args=("approve", lambda: ingestion.approve(bid, "pytest_admin"))),
              threading.Thread(target=run, args=("reject", lambda: ingestion.reject(bid, "pytest_admin", "race")))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sorted(v[0] for v in out.values()) == ["err", "ok"], out
        loser = next(v for v in out.values() if v[0] == "err")
        assert loser[1] == 409
        status = db.fetch_one("SELECT status FROM app.ingest_batches WHERE id = %s", (bid,))["status"]
        imported = db.fetch_one("SELECT count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = %s AND status = 'imported'", (bid,))["n"]
        assert (status == "approved") == (imported > 0)          # a rejected batch never has imported rows


@needs_db
def test_reprocess_of_a_processing_batch_is_409(client, users):
    from app.core import db
    bid = _awaiting_batch(client, users)
    db.execute("UPDATE app.ingest_batches SET status = 'processing' WHERE id = %s", (bid,))
    r = client.post(f"/data/batches/{bid}/reprocess", headers={**SERVICE}, json={})
    assert r.status_code == 409
    assert db.fetch_one("SELECT count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = %s", (bid,))["n"] == 2     # nothing cleared


# ------------------------------------------------------------------ 5. cross-batch duplicates
@needs_db
def test_overlapping_files_processed_concurrently_import_each_key_once(client, users):
    from app.core import db
    from app.services import ingestion
    base = random.randint(100000, 600000)
    shared = [_row(base + i, "85123A", 6) for i in range(300)]
    files = [_csv(shared + [_row(base + 1000 + i, "71053") for i in range(50)]),
             _csv(list(reversed(shared)) + [_row(base + 2000 + i, "71053") for i in range(50)])]
    batches = [ingestion.create_batch(f, "o.csv", f"{SOURCE} {i}", "pytest_admin")[0]["id"] for i, f in enumerate(files)]
    barrier = threading.Barrier(2)

    def run(bid):
        barrier.wait()
        ingestion.process_batch(bid, "pytest_admin")
    ts = [threading.Thread(target=run, args=(b,)) for b in batches]
    [t.start() for t in ts]
    [t.join() for t in ts]
    dup = db.fetch_all("""SELECT natural_key, count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = ANY(%s) AND status IN ('pending', 'imported')
                          GROUP BY natural_key HAVING count(*) > 1""", (batches,))
    assert dup == []
    kept = db.fetch_one("SELECT count(DISTINCT natural_key) AS n FROM app.ingest_rows_staging WHERE batch_id = ANY(%s)", (batches,))["n"]
    live = db.fetch_one("SELECT count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = ANY(%s) AND status = 'pending'", (batches,))["n"]
    assert kept == 400 and live == 400            # 300 shared + 50 + 50, each imported once


# ------------------------------------------------------------------ 6. raw exception text
@needs_db
def test_failed_batch_error_is_redacted(client, users, monkeypatch):
    from app.core import db
    from app.services import ingestion
    monkeypatch.setattr(ingestion, "read_table", lambda c, f: (_ for _ in ()).throw(
        RuntimeError("connect failed password=hunter2secret postgres://user:pw123@db.internal/x " + "z" * 500)))
    n = random.randint(900000, 999000)
    r = client.post("/data/upload", headers=users["analyst"], files={"file": ("t.csv", _csv([_row(n)]))}, data={"source_name": SOURCE})
    assert r.status_code == 500 and "hunter2" not in r.text
    row = db.fetch_one("SELECT status, error FROM app.ingest_batches WHERE source_name = %s ORDER BY id DESC LIMIT 1", (SOURCE,))
    assert row["status"] == "failed" and row["error"].startswith("RuntimeError")
    assert "hunter2" not in row["error"] and "pw123" not in row["error"] and "db.internal" not in row["error"] and len(row["error"]) < 200


# ------------------------------------------------------------------ 7. /errors/report context cap, redact slicing
@needs_db
def test_error_report_context_is_capped(client, users):
    ok = client.post("/errors/report", headers=users["viewer"], json={"message": "boom", "context": {"k": "v" * 1000}})
    assert ok.status_code == 200, ok.text
    big = client.post("/errors/report", headers=users["viewer"], json={"message": "boom", "context": {"k": "v" * 25_000}})
    assert big.status_code == 422
    deep = client.post("/errors/report", headers=SERVICE, json={"message": "boom", "context": {f"k{i}": "x" * 100 for i in range(300)}})
    assert deep.status_code == 422


def test_redact_text_slices_before_running_regexes(monkeypatch):
    from app.services.reliability import redact
    lengths = []

    class Spy:
        def sub(self, repl, s):
            lengths.append(len(s))
            return s
    monkeypatch.setattr(redact, "_PATTERNS", [(Spy(), "x")])
    out = redact.redact_text("a" * 1_000_000, 200)
    assert lengths == [200] and len(out) == 200
    monkeypatch.undo()
    assert "[REDACTED]" in redact.redact_text("token=abcdef123456", 2000)


# ------------------------------------------------------------------ 8. (format() is in tests/test_sql_guard.py)
# ------------------------------------------------------------------ minor: health refresh gate, purge function
@needs_db
def test_health_refresh_is_manager_plus(client, users, monkeypatch):
    from app.services.reliability import health
    calls = []
    monkeypatch.setattr(health, "check_all", lambda refresh=False: calls.append(refresh) or [])
    assert client.get("/health/services?refresh=true", headers=users["viewer"]).status_code == 200
    assert client.get("/health/services?refresh=true", headers=users["analyst"]).status_code == 200
    assert calls == [False, False]
    assert client.get("/health/services?refresh=true", headers=users["manager"]).status_code == 200
    assert client.get("/health/services?refresh=true", headers=SERVICE).status_code == 200
    assert calls == [False, False, True, True]


@needs_db
def test_purge_function_counts_audit_rows_and_has_no_swallowed_diagnostics(client):
    from app.core import db
    src = db.fetch_one("SELECT pg_get_functiondef('app.purge_reliability(int)'::regprocedure) AS d")["d"]
    for line in src.splitlines():
        if "--" in line:
            assert "GET DIAGNOSTICS" not in line.split("--", 1)[1], line
    assert src.count("GET DIAGNOSTICS") == 9          # one per DELETE: none swallowed by a comment
    assert isinstance(db.fetch_one("SELECT app.purge_reliability(3650) AS n")["n"], int)
