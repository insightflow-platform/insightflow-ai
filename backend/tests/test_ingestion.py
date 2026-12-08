"""WF-07 ingestion: row rules, staging, quarantine, dedup, reconciliation, approval, resume, limits."""
from __future__ import annotations

import io
import random

import pandas as pd
import pytest

from tests.conftest import SERVICE, needs_db

SOURCE = "pytest ingestion"
HEADER = "Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country"


# ------------------------------------------------------------------ pure rules (no database)
def _v(**kw):
    from app.services import ingestion
    raw = {"invoice_no": "560001", "stock_code": "85123a", "description": "WHITE HANGING HEART", "quantity": "6", "invoice_ts": "2011-06-01 10:00:00",
           "unit_price": "2.55", "customer_id": "17850", "country": "united kingdom", **kw}
    ts = pd.to_datetime(raw["invoice_ts"], errors="coerce")
    return ingestion.validate_row(raw, ts, pd.Timestamp("2011-12-09"))


def test_clean_row_is_normalised():
    row, reasons = _v()
    assert not reasons and row["stock_code"] == "85123A" and row["country"] == "United Kingdom"
    assert row["invoice_type"] == "sale" and row["coerced"] is False and len(row["natural_key"]) == 64


def test_coercion_and_missing_value_rules():
    row, reasons = _v(quantity="6.0", customer_id="17850.0")
    assert not reasons and row["quantity"] == 6 and row["customer_id"] == "17850" and row["coerced"] is True
    row, _ = _v(customer_id="")
    assert row["customer_id"] is None and row["coerced"] is True            # guest checkout rule
    row, _ = _v(description="")
    assert row["description"] == "UNKNOWN" and row["coerced"] is True


@pytest.mark.parametrize("override,code", [
    ({"quantity": "0"}, "zero_quantity"), ({"quantity": "-3"}, "quantity_sign_mismatch"), ({"quantity": "abc"}, "invalid_quantity"),
    ({"quantity": "2.5"}, "invalid_quantity"), ({"unit_price": "0"}, "zero_price"), ({"unit_price": "-1"}, "negative_price"),
    ({"unit_price": "1,25"}, "invalid_price"), ({"invoice_ts": "not a date"}, "invalid_timestamp"),
    ({"invoice_ts": "2031-01-01 00:00:00"}, "future_timestamp"), ({"invoice_ts": "1999-01-01 00:00:00"}, "timestamp_too_old"),
    ({"invoice_no": ""}, "missing_required"), ({"invoice_no": "XYZ"}, "invalid_invoice_format"),
    ({"invoice_no": "A563185"}, "adjustment_invoice_not_supported"), ({"country": ""}, "missing_required"),
    ({"stock_code": "X" * 40}, "field_too_long"),
])
def test_rejection_reasons(override, code):
    row, reasons = _v(**override)
    assert row is None and code in {r["code"] for r in reasons}


def test_cancellation_needs_negative_quantity():
    ok, r1 = _v(invoice_no="C560002", quantity="-2")
    assert ok and ok["invoice_type"] == "cancellation"
    bad, r2 = _v(invoice_no="C560002", quantity="2")
    assert bad is None and r2[0]["code"] == "quantity_sign_mismatch"


def test_header_aliases_and_missing_columns():
    from app.services import ingestion
    mapping, missing = ingestion.canonical_columns(HEADER.split(","))
    assert not missing and mapping["Customer ID"] == "customer_id" and mapping["Price"] == "unit_price"
    _, missing = ingestion.canonical_columns(["Invoice", "StockCode", "Quantity"])
    assert set(missing) == {"invoice_ts", "unit_price", "country"}


def test_natural_key_ignores_description_and_is_stable():
    from app.services import ingestion
    a = _v()[0]["natural_key"]
    assert a == _v(description="OTHER TEXT")[0]["natural_key"]
    assert a != _v(quantity="7")[0]["natural_key"]
    assert ingestion.natural_key("1", "A", pd.Timestamp("2011-01-01"), 1, 1.0, None) == ingestion.natural_key("1", "A", pd.Timestamp("2011-01-01"), 1, 1.0, "")


# ------------------------------------------------------------------ API / database
def _login(client, username: str, role: str) -> dict:
    from app.core import db
    from app.core.security import hash_password
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)
                  ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role""",
               (username, username, hash_password("pytest-pass-123"), role))
    r = client.post("/auth/login", json={"username": username, "password": "pytest-pass-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def analyst(client):
    return _login(client, "pytest_analyst", "analyst")


@pytest.fixture(scope="module")
def viewer(client):
    return _login(client, "pytest_viewer", "viewer")


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    from app.core import db
    if db._pools.get("app"):
        db.execute("DELETE FROM app.ingest_batches WHERE source_name LIKE 'pytest%'")


def _csv(rows: list[str]) -> bytes:
    return ("\n".join([HEADER, *rows]) + "\n").encode()


def _inv() -> int:
    return random.randint(700000, 899999)


def _upload(client, headers, content: bytes, name="t.csv", source=SOURCE):
    return client.post("/data/upload", headers=headers, files={"file": (name, content)}, data={"source_name": source})


def _core_lines() -> int:
    from app.core import db
    return db.fetch_one("SELECT count(*) AS n FROM core.invoice_lines")["n"]


@needs_db
def test_upload_stages_quarantines_and_reconciles(client, analyst):
    n = _inv()
    good1 = f"{n},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"
    rows = [good1, good1,                                                       # in-file duplicate
            f"{n},71053,LANTERN,2.0,2011-06-01 10:00:00,3.39,17850.0,United Kingdom",   # coerced
            f"{n + 1},22752,SET,4,2011-06-01 10:05:00,7.65,,United Kingdom",              # guest checkout (coerced)
            f"{n + 2},22752,SET,0,2011-06-01 10:05:00,7.65,17850,United Kingdom",         # zero quantity -> quarantine
            f"{n + 3},22752,SET,4,not-a-date,7.65,17850,United Kingdom"]                  # bad date -> quarantine
    before = _core_lines()
    r = _upload(client, analyst, _csv(rows))
    assert r.status_code == 201, r.text
    b = r.json()
    rec = b["reconciliation"]
    assert rec == {"total": 6, "imported": 0, "rejected": 2, "duplicate": 1, "pending": 3, "balanced": True}
    assert b["status"] == "awaiting_approval" and b["idempotent_replay"] is False
    # score = 100 * (clean 1 + 0.5 * coerced 2) / (6 - 1 duplicate) = 40
    assert b["quality_score"] == 40.0
    assert b["quality"]["rejection_reasons"] == {"zero_quantity": 1, "invalid_timestamp": 1}
    d = client.get(f"/data/batches/{b['id']}", headers=analyst).json()
    assert {q["row_no"] for q in d["quarantine_sample"]} == {5, 6} and d["quarantine_sample"][0]["reasons"][0]["code"] == "zero_quantity"
    assert [e["action"] for e in d["events"]] == ["uploaded", "processed"] and d["checkpoint"]["rows_done"] == 6
    assert _core_lines() == before                                              # staging never touches core


@needs_db
def test_identical_upload_is_an_idempotent_replay(client, analyst):
    content = _csv([f"{_inv()},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"])
    a = _upload(client, analyst, content).json()
    b = _upload(client, analyst, content).json()
    assert b["id"] == a["id"] and b["idempotent_replay"] is True
    assert len(client.get("/data/batches?limit=200", headers=analyst).json()["items"]) >= 1


@needs_db
def test_duplicates_against_other_batches_and_core(client, analyst):
    from app.core import db
    n = _inv()
    line = f"{n},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"
    first = _upload(client, analyst, _csv([line]), source="pytest ingestion a").json()
    second = _upload(client, analyst, _csv([line, f"{n + 1},85123A,HEART,1,2011-06-01 10:00:00,2.55,17850,United Kingdom"]), source="pytest ingestion b").json()
    assert second["reconciliation"]["duplicate"] == 1 and second["reconciliation"]["pending"] == 1
    assert db.fetch_one("SELECT duplicate_of FROM app.ingest_rows_staging WHERE batch_id = %s AND row_no = 1", (second["id"],))["duplicate_of"] == f"batch:{first['id']}"
    c = db.fetch_one("""SELECT l.invoice_no, l.stock_code, l.invoice_ts, l.quantity, l.unit_price, l.customer_id, l.country, p.description
                        FROM core.invoice_lines l JOIN core.products p USING (stock_code)
                        WHERE l.invoice_type = 'sale' AND l.customer_id IS NOT NULL AND l.invoice_no ~ '^[0-9]{6}$'
                          AND l.stock_code ~ '^[0-9A-Z]+$' AND l.unit_price > 0 AND l.quantity > 0 LIMIT 1""")
    core_line = f"{c['invoice_no']},{c['stock_code']},X,{c['quantity']},{c['invoice_ts']:%Y-%m-%d %H:%M:%S},{c['unit_price']},{c['customer_id']},{c['country']}"
    third = _upload(client, analyst, _csv([core_line]), source="pytest ingestion c").json()
    assert third["reconciliation"]["duplicate"] == 1 and third["status"] == "rejected"      # nothing left to import
    assert db.fetch_one("SELECT duplicate_of FROM app.ingest_rows_staging WHERE batch_id = %s", (third["id"],))["duplicate_of"] == "core"


@needs_db
def test_approval_is_admin_only_idempotent_and_never_touches_core(client, analyst, viewer, user_headers):
    before = _core_lines()
    b = _upload(client, analyst, _csv([f"{_inv()},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"])).json()
    assert client.post(f"/data/batches/{b['id']}/approve", headers=analyst).status_code == 403
    assert client.post(f"/data/batches/{b['id']}/approve", headers=viewer).status_code == 403
    assert client.post(f"/data/batches/{b['id']}/approve").status_code == 401
    ok = client.post(f"/data/batches/{b['id']}/approve", headers=user_headers, json={"note": "checked"})
    assert ok.status_code == 200, ok.text
    a = ok.json()
    assert a["status"] == "approved" and a["reconciliation"] == {"total": 1, "imported": 1, "rejected": 0, "duplicate": 0, "pending": 0, "balanced": True}
    assert a["approved_by"] == "pytest_admin" and a["core_load"]["status"] == "not_run"
    again = client.post(f"/data/batches/{b['id']}/approve", headers=user_headers).json()
    assert again["idempotent_replay"] is True
    assert client.post(f"/data/batches/{b['id']}/reprocess", headers=user_headers).status_code == 409   # approved is frozen
    assert _core_lines() == before


@needs_db
def test_min_quality_gate_and_reject(client, analyst, user_headers):
    n = _inv()
    b = _upload(client, analyst, _csv([f"{n},85123A,HEART,6.0,2011-06-01 10:00:00,2.55,,United Kingdom"])).json()
    assert b["quality_score"] == 50.0
    r = client.post(f"/data/batches/{b['id']}/approve", headers=user_headers, json={"min_quality_score": 80})
    assert r.status_code == 409 and "below" in r.json()["detail"]["error"]
    rej = client.post(f"/data/batches/{b['id']}/reject", headers=user_headers, json={"reason": "poor quality"}).json()
    assert rej["status"] == "rejected"
    assert client.post(f"/data/batches/{b['id']}/approve", headers=user_headers).status_code == 409


@needs_db
def test_permissions_and_file_validation(client, analyst, viewer, monkeypatch):
    from app.services import ingestion
    ok = _csv([f"{_inv()},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"])
    assert client.post("/data/upload", files={"file": ("a.csv", ok)}).status_code == 401
    assert _upload(client, viewer, ok).status_code == 403
    assert _upload(client, analyst, ok, name="a.txt").status_code == 415
    assert _upload(client, analyst, b"", name="a.csv").status_code == 422
    r = _upload(client, analyst, b"Invoice,StockCode,Quantity\n560001,A,1\n")
    assert r.status_code == 422 and set(r.json()["detail"]["missing"]) == {"invoice_ts", "unit_price", "country"}
    assert "Traceback" not in r.text
    monkeypatch.setattr(ingestion, "MAX_BYTES", 100)
    assert _upload(client, analyst, ok).status_code == 413
    monkeypatch.setattr(ingestion, "MAX_BYTES", 10_000_000)
    monkeypatch.setattr(ingestion, "MAX_ROWS", 3)
    big = _csv([f"{_inv()},85123A,HEART,{i + 1},2011-06-01 10:00:00,2.55,17850,United Kingdom" for i in range(5)])
    r = _upload(client, analyst, big)
    assert r.status_code == 413 and "limit" in r.json()["detail"]["error"]
    bid = r.json()["detail"]["batch_id"]
    assert client.get(f"/data/batches/{bid}", headers=analyst).json()["status"] == "rejected"      # audit row kept


@needs_db
def test_xlsx_upload(client, analyst):
    df = pd.DataFrame({"Invoice": [str(_inv())], "StockCode": ["85123A"], "Description": ["HEART"], "Quantity": [6],
                       "InvoiceDate": [pd.Timestamp("2011-06-01 10:00:00")], "Price": [2.55], "Customer ID": [17850], "Country": ["United Kingdom"]})
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    r = _upload(client, analyst, buf.getvalue(), name="sales.xlsx")
    assert r.status_code == 201, r.text
    assert r.json()["reconciliation"]["pending"] == 1 and r.json()["reconciliation"]["balanced"]


@needs_db
def test_interrupted_batch_resumes_from_checkpoint(client, analyst, user_headers, monkeypatch):
    from app.core import db
    from app.services import ingestion
    monkeypatch.setattr(ingestion, "CHUNK", 100)
    n = _inv()
    rows = [f"{n + i // 3},85123A,HEART,{i % 5 + 1},2011-06-01 10:{i % 60:02d}:00,2.55,17850,United Kingdom" for i in range(350)]
    rows[10] = f"{n},85123A,HEART,0,2011-06-01 10:00:00,2.55,17850,United Kingdom"        # a quarantined row
    b, _ = ingestion.create_batch(_csv(rows), "big.csv", SOURCE, "pytest")
    partial = ingestion.process_batch(b["id"], "pytest", stop_after_rows=100)
    assert partial["status"] == "processing" and partial["checkpoint"]["rows_done"] == 100
    done = client.post(f"/data/batches/{b['id']}/reprocess", headers=user_headers, json={"resume": True}).json()
    assert done["status"] == "awaiting_approval" and done["checkpoint"]["rows_done"] == 350
    rec = done["reconciliation"]
    assert rec["total"] == 350 and rec["balanced"] and rec["rejected"] == 1
    staged = db.fetch_one("SELECT count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = %s", (b["id"],))["n"]
    assert staged == 350 - rec["rejected"]                                            # no row lost or double-counted
    evs = [e["action"] for e in client.get(f"/data/batches/{b['id']}", headers=user_headers).json()["events"]]
    assert "resumed" in evs and "reprocessed" in evs
    full = client.post(f"/data/batches/{b['id']}/reprocess", headers=user_headers, json={"reason": "rules changed"}).json()   # clean restart
    assert full["reconciliation"] == rec


@needs_db
def test_sources_and_quality_endpoints(client, analyst):
    _upload(client, analyst, _csv([f"{_inv()},85123A,HEART,6,2011-06-01 10:00:00,2.55,17850,United Kingdom"]))
    s = client.get("/data/sources", headers=analyst).json()
    names = {x["name"] for x in s["sources"]}
    assert "UCI Online Retail II (core dataset)" in names and SOURCE in names and s["upload_limits"]["max_rows"] > 0
    q = client.get("/data/quality", headers=analyst).json()
    assert q["core_dataset"]["lines"] > 1_000_000 and 0 < q["core_dataset"]["guest_checkout_pct"] < 100
    assert q["ingestion"]["batches"] >= 1 and "quality_score" in q["rules"]
    assert client.get("/data/quality").status_code == 401
    assert client.get("/data/batches", headers=SERVICE).status_code == 200
