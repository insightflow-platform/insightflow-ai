"""WF-07 data ingestion: CSV/XLSX upload -> staging -> validation -> approval.

Nothing here ever writes to the `core` schema (the app role only has SELECT there). A batch moves through
    received -> processing -> awaiting_approval -> approved        (or rejected / failed)
and only an ADMIN approval turns its staged rows from `pending` into `imported`; loading `imported` rows into the
core tables is a separate step run with the database owner role, outside this service.

Rules (all reported back per batch):
  schema      required columns: invoice_no, stock_code, quantity, invoice_ts, unit_price, country (header aliases such as the
              UCI names Invoice / StockCode / InvoiceDate / Price / Customer ID are recognised); a missing required column
              rejects the whole file.
  coercion    quantity "6.0" -> 6, customer "12345.0" -> "12345", price "1,25" is NOT guessed (rejected), whitespace is stripped,
              stock codes upper-cased, country title-cased. A row that needed coercion or a fill counts as `coerced`.
  missing     customer_id -> guest checkout (NULL, coerced); description -> 'UNKNOWN' (coerced);
              any other required value -> row quarantined.
  quarantine  bad invoice format, adjustment ('A') invoices, zero or sign-inconsistent quantity (sale > 0, cancellation < 0),
              price < 0 or = 0, unparseable / future / pre-2000 timestamps, over-long fields. Reasons are stored with the raw row.
  duplicates  natural key = sha256(invoice_no | stock_code | timestamp | quantity | price | customer); a row whose key is already in
              the same file, another live batch, or core.invoice_lines is a `duplicate` (kept for reconciliation, never imported).
  quality     score = 100 * (clean + 0.5 * coerced) / (total - duplicates); quarantined rows count as 0.
  limits      INGEST_MAX_BYTES (default 10 MB) and INGEST_MAX_ROWS (default 100,000).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import os
import re
import zipfile
from collections import Counter

import pandas as pd
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core import db
from app.services.reliability.redact import redact_text

MAX_BYTES = int(os.environ.get("INGEST_MAX_BYTES", 10 * 1024 * 1024))
MAX_ROWS = int(os.environ.get("INGEST_MAX_ROWS", 100_000))
MAX_XLSX_UNCOMPRESSED = int(os.environ.get("INGEST_MAX_XLSX_UNCOMPRESSED", 50 * 1024 * 1024))
MAX_XLSX_RATIO = 100
CHUNK = 2000
# Serialises dedup + insert across concurrent batches so a natural key is imported at most once.
_DEDUP_LOCK = 7_310_001
REQUIRED = ["invoice_no", "stock_code", "quantity", "invoice_ts", "unit_price", "country"]
OPTIONAL = ["description", "customer_id"]
ALIASES = {
    "invoice_no": ["invoice", "invoiceno", "invoicenumber"], "stock_code": ["stockcode", "sku", "productcode"],
    "description": ["description", "productname"], "quantity": ["quantity", "qty"],
    "invoice_ts": ["invoicedate", "invoicets", "invoicetimestamp", "date", "timestamp", "datetime"],
    "unit_price": ["price", "unitprice"], "customer_id": ["customerid", "customer", "customerno"], "country": ["country"],
}
_ALIAS_TO_CANON = {re.sub(r"[^a-z0-9]", "", a): c for c, al in ALIASES.items() for a in al + [c]}
_INVOICE_RE = re.compile(r"^[A-Za-z]?\d{4,10}$")
RULES = {
    "required_columns": REQUIRED, "optional_columns": OPTIONAL,
    "missing_values": {"customer_id": "filled as guest checkout (NULL), counted as coerced", "description": "filled with 'UNKNOWN', counted as coerced",
                       "other required fields": "row quarantined"},
    "quarantine_reasons": ["missing_required", "invalid_invoice_format", "adjustment_invoice_not_supported", "invalid_quantity",
                           "zero_quantity", "quantity_sign_mismatch", "invalid_price", "negative_price", "zero_price", "invalid_timestamp",
                           "future_timestamp", "timestamp_too_old", "field_too_long"],
    "duplicate_key": "sha256(invoice_no|stock_code|timestamp|quantity|price|customer)",
    "quality_score": "100 * (clean + 0.5 * coerced) / (total - duplicates)",
    "limits": {"max_bytes": MAX_BYTES, "max_rows": MAX_ROWS},
}


class IngestError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


# ------------------------------------------------------------------ parsing
def canonical_columns(columns) -> tuple[dict[str, str], list[str]]:
    """Map file headers to canonical names. Returns (mapping header->canonical, missing required)."""
    mapping: dict[str, str] = {}
    for c in columns:
        canon = _ALIAS_TO_CANON.get(re.sub(r"[^a-z0-9]", "", str(c).lower()))
        if canon and canon not in mapping.values():
            mapping[c] = canon
    return mapping, [r for r in REQUIRED if r not in mapping.values()]


def _check_xlsx_zip(content: bytes) -> None:
    """Reject zip bombs before any parser sees the workbook."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as exc:
        raise IngestError(422, "the Excel file is corrupt or unreadable") from exc
    total = sum(i.file_size for i in infos)
    if total > MAX_XLSX_UNCOMPRESSED:
        raise IngestError(422, f"the workbook expands to {total:,} bytes; the limit is {MAX_XLSX_UNCOMPRESSED:,}")
    for i in infos:
        if i.file_size and i.file_size / max(i.compress_size, 1) > MAX_XLSX_RATIO:
            raise IngestError(422, "the workbook has a suspiciously high compression ratio (possible zip bomb)")


def _read_xlsx(content: bytes) -> pd.DataFrame:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(r)
            if len(rows) > MAX_ROWS + 1:          # header + MAX_ROWS + 1 -> over the limit, stop reading
                break
    finally:
        wb.close()
    if not rows:
        raise IngestError(422, "the file is empty")
    header = ["" if h is None else str(h) for h in rows[0]]
    body = [["" if v is None else str(v) for v in r] for r in rows[1:]]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in body]
    return pd.DataFrame(body, columns=header, dtype=str)


def read_table(content: bytes, filename: str) -> pd.DataFrame:
    ext = os.path.splitext(filename.lower())[1]
    if ext == ".csv":
        for enc in ("utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False, encoding=enc, on_bad_lines="error")
            except UnicodeDecodeError:
                continue
            except pd.errors.EmptyDataError as exc:
                raise IngestError(422, "the file is empty") from exc
            except pd.errors.ParserError as exc:     # ragged rows, broken quoting: corrupt input, not a server fault
                raise IngestError(422, f"the CSV is malformed: {str(exc).splitlines()[0][:160]}") from exc
        raise IngestError(422, "the file is not readable text (try UTF-8 CSV)")
    if ext == ".xlsx":
        _check_xlsx_zip(content)
        try:
            return _read_xlsx(content)
        except IngestError:
            raise
        except Exception as exc:  # noqa: BLE001 - zip/xml errors from a corrupt workbook
            raise IngestError(422, "the Excel file is corrupt or unreadable") from exc
    raise IngestError(415, "only .csv and .xlsx files are accepted")


# ------------------------------------------------------------------ row validation
def _s(v) -> str:
    return "" if v is None else str(v).strip()


def natural_key(invoice_no: str, stock_code: str, ts: pd.Timestamp, qty: int, price: float, customer: str | None) -> str:
    raw = "|".join([invoice_no, stock_code, ts.strftime("%Y-%m-%d %H:%M:%S"), str(qty), f"{price:.2f}", customer or ""])
    return hashlib.sha256(raw.encode()).hexdigest()


def validate_row(raw: dict, ts: pd.Timestamp | None, now: pd.Timestamp) -> tuple[dict | None, list[dict]]:
    """-> (clean row or None, reasons). `ts` is the already-parsed timestamp (NaT/None if unparseable)."""
    reasons: list[dict] = []
    coerced = False

    def bad(field: str, code: str, msg: str) -> None:
        reasons.append({"field": field, "code": code, "message": msg})

    inv, code = _s(raw.get("invoice_no")), _s(raw.get("stock_code")).upper()
    country, qty_s, price_s = _s(raw.get("country")), _s(raw.get("quantity")), _s(raw.get("unit_price"))
    for field, val in (("invoice_no", inv), ("stock_code", code), ("country", country), ("quantity", qty_s), ("unit_price", price_s)):
        if not val:
            bad(field, "missing_required", f"{field} is empty")
    if inv and not _INVOICE_RE.match(inv):
        bad("invoice_no", "invalid_invoice_format", f"'{inv[:20]}' is not an invoice number")
    inv_type = "sale"
    if inv and inv[0].upper() == "C":
        inv_type = "cancellation"
    elif inv and inv[0].upper() == "A":
        bad("invoice_no", "adjustment_invoice_not_supported", "adjustment invoices are not accepted through upload")
    qty = None
    if qty_s:
        try:
            q = float(qty_s)
            if q != int(q):
                raise ValueError
            qty = int(q)
            coerced |= qty_s != str(qty)
        except (ValueError, OverflowError):
            bad("quantity", "invalid_quantity", f"'{qty_s[:20]}' is not a whole number")
    if qty is not None:
        if qty == 0:
            bad("quantity", "zero_quantity", "quantity is 0")
        elif (inv_type == "sale" and qty < 0) or (inv_type == "cancellation" and qty > 0):
            bad("quantity", "quantity_sign_mismatch", f"{inv_type} with quantity {qty}")
        elif abs(qty) > 2_000_000:
            bad("quantity", "invalid_quantity", "quantity out of range")
    price = None
    if price_s:
        try:
            price = round(float(price_s), 2)
            if price != price or price in (float("inf"), float("-inf")):
                raise ValueError
        except ValueError:
            bad("unit_price", "invalid_price", f"'{price_s[:20]}' is not a number")
    if price is not None:
        if price < 0:
            bad("unit_price", "negative_price", f"price {price}")
        elif price == 0:
            bad("unit_price", "zero_price", "price is 0")
        elif price > 1_000_000:
            bad("unit_price", "invalid_price", "price out of range")
    if ts is None or pd.isna(ts):
        bad("invoice_ts", "invalid_timestamp", f"'{_s(raw.get('invoice_ts'))[:30]}' is not a date/time")
    elif ts > now + pd.Timedelta(days=1):
        bad("invoice_ts", "future_timestamp", f"{ts:%Y-%m-%d} is in the future")
    elif ts < pd.Timestamp("2000-01-01"):
        bad("invoice_ts", "timestamp_too_old", f"{ts:%Y-%m-%d} is before 2000")
    if len(inv) > 20 or len(code) > 30 or len(country) > 60 or len(_s(raw.get("description"))) > 300 or len(_s(raw.get("customer_id"))) > 30:
        bad("row", "field_too_long", "a field exceeds its maximum length")
    cust = _s(raw.get("customer_id"))
    if cust.lower() in ("", "nan", "none", "null"):
        cust, coerced = None, True              # guest checkout
    elif re.fullmatch(r"\d+\.0+", cust):
        cust, coerced = cust.split(".")[0], True
    desc = _s(raw.get("description"))
    if not desc:
        desc, coerced = "UNKNOWN", True
    if reasons:
        return None, reasons
    country = country.title() if country.islower() or country.isupper() else country
    return {"invoice_no": inv.upper(), "invoice_type": inv_type, "invoice_ts": ts.to_pydatetime(), "stock_code": code, "description": desc[:300],
            "quantity": qty, "unit_price": price, "customer_id": cust, "country": country, "coerced": coerced,
            "natural_key": natural_key(inv.upper(), code, ts, qty, price, cust)}, []


# ------------------------------------------------------------------ batch lifecycle
def _batch(batch_id: int) -> dict:
    b = db.fetch_one("SELECT * FROM app.ingest_batches WHERE id = %s", (batch_id,))
    if not b:
        raise IngestError(404, f"batch {batch_id} not found")
    return b


def _event(batch_id: int, action: str, actor: str | None, detail: dict | None = None) -> None:
    db.execute("INSERT INTO app.ingest_events (batch_id, action, actor, detail) VALUES (%s,%s,%s,%s)",
               (batch_id, action, actor, Jsonb(detail or {})))


def _iso(v):
    return v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else v


def batch_out(b: dict) -> dict:
    out = {k: _iso(v) for k, v in b.items()}
    out["quality_score"] = float(b["quality_score"]) if b.get("quality_score") is not None else None
    c = b.get("counts") or {}
    out["reconciliation"] = {**{k: c.get(k, 0) for k in ("total", "imported", "rejected", "duplicate", "pending")},
                             "balanced": bool(c) and c.get("total", 0) == sum(c.get(k, 0) for k in ("imported", "rejected", "duplicate", "pending"))}
    return out


def create_batch(content: bytes, filename: str, source_name: str, actor: str) -> tuple[dict, bool]:
    """Store the upload and the batch row. Returns (batch, replayed). Re-uploading an identical file for the same
    source returns the existing live batch (safe for n8n retries)."""
    if len(content) > MAX_BYTES:
        raise IngestError(413, f"file is {len(content):,} bytes; the limit is {MAX_BYTES:,}")
    if not content:
        raise IngestError(422, "the file is empty")
    safe_name = re.sub(r"[^A-Za-z0-9._ -]", "_", os.path.basename(filename or "upload"))[:120] or "upload"
    ext = os.path.splitext(safe_name.lower())[1]
    if ext not in (".csv", ".xlsx"):
        raise IngestError(415, "only .csv and .xlsx files are accepted")
    sha = hashlib.sha256(content).hexdigest()
    source = re.sub(r"[^A-Za-z0-9._ -]", "_", source_name or "manual upload")[:80]
    with db.app_conn() as conn:
        with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"ingest:{sha}",))
            cur.execute("""SELECT * FROM app.ingest_batches WHERE file_sha256 = %s AND source_name = %s
                           AND status NOT IN ('rejected', 'failed') ORDER BY id DESC LIMIT 1""", (sha, source))
            old = cur.fetchone()
            if old:
                return old, True
            cur.execute("""INSERT INTO app.ingest_batches (source_name, filename, file_sha256, file_bytes, uploaded_by, status)
                           VALUES (%s,%s,%s,%s,%s,'received') RETURNING *""", (source, safe_name, sha, len(content), actor))
            b = cur.fetchone()
            cur.execute("INSERT INTO app.ingest_files (batch_id, content) VALUES (%s, %s)", (b["id"], content))
    _event(b["id"], "uploaded", actor, {"filename": safe_name, "bytes": len(content), "sha256": sha})
    return b, False


def _existing_keys(batch_id: int, chunk_first_row: int, keys: list[str]) -> dict[str, str]:
    rows = db.fetch_all(
        """SELECT s.natural_key, s.batch_id FROM app.ingest_rows_staging s JOIN app.ingest_batches b ON b.id = s.batch_id
           WHERE s.natural_key = ANY(%s) AND s.status IN ('pending', 'imported') AND b.status NOT IN ('rejected', 'failed')
             AND NOT (s.batch_id = %s AND s.row_no >= %s)""", (keys, batch_id, chunk_first_row))
    return {r["natural_key"]: ("file" if r["batch_id"] == batch_id else f"batch:{r['batch_id']}") for r in rows}


def _core_keys(invoice_nos: list[str]) -> set[str]:
    rows = db.fetch_all("""SELECT invoice_no, stock_code, invoice_ts, quantity, unit_price, customer_id
                           FROM core.invoice_lines WHERE invoice_no = ANY(%s)""", (invoice_nos,))
    return {natural_key(r["invoice_no"], r["stock_code"], pd.Timestamp(r["invoice_ts"]), r["quantity"], float(r["unit_price"]), r["customer_id"])
            for r in rows}


def process_batch(batch_id: int, actor: str, stop_after_rows: int | None = None) -> dict:
    """Validate + stage the stored file chunk by chunk, saving a checkpoint after every chunk. Safe to call again:
    it resumes at checkpoint.rows_done and every insert is idempotent. `stop_after_rows` simulates an interruption."""
    b = _batch(batch_id)
    if b["status"] in ("approved",):
        raise IngestError(409, "an approved batch cannot be processed again")
    f = db.fetch_one("SELECT content FROM app.ingest_files WHERE batch_id = %s", (batch_id,))
    if not f:
        raise IngestError(409, "the stored file is gone; upload again")
    resumed_from = int((b["checkpoint"] or {}).get("rows_done", 0))
    db.execute("UPDATE app.ingest_batches SET status = 'processing', error = NULL, updated_at = now() WHERE id = %s", (batch_id,))
    try:
        df = read_table(bytes(f["content"]), b["filename"])
        mapping, missing = canonical_columns(df.columns)
        if missing:
            raise IngestError(422, f"missing required column(s): {', '.join(missing)}", missing=missing, columns_found=list(map(str, df.columns))[:30])
        if len(df) > MAX_ROWS:
            raise IngestError(413, f"{len(df):,} rows; the limit is {MAX_ROWS:,}")
        if len(df) == 0:
            raise IngestError(422, "the file has no data rows")
        df = df.rename(columns=mapping)
        df = df[[c for c in REQUIRED + OPTIONAL if c in df.columns]]
        total = len(df)
        now = pd.Timestamp.now()
        if resumed_from:
            _event(batch_id, "resumed", actor, {"from_row": resumed_from})
        for start in range(resumed_from, total, CHUNK):
            chunk = df.iloc[start:start + CHUNK]
            ts = pd.to_datetime(chunk["invoice_ts"].astype(str).str.strip(), errors="coerce", format="mixed")
            ok_rows, bad_rows = [], []
            for i, (idx, raw) in enumerate(chunk.to_dict("index").items()):
                row_no = start + i + 1
                clean, reasons = validate_row(raw, ts.iloc[i], now)
                (ok_rows if clean else bad_rows).append((row_no, clean, raw, reasons))
            with db.app_conn() as conn, conn.transaction():
                with conn.cursor() as cur:
                    # serialise dedup + insert across batches: a key is checked and written under one lock
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", (_DEDUP_LOCK,))
                    keys = [c["natural_key"] for _, c, _, _ in ok_rows]
                    existing = _existing_keys(batch_id, start + 1, keys) if keys else {}
                    in_core = _core_keys(sorted({c["invoice_no"] for _, c, _, _ in ok_rows})) if ok_rows else set()
                    seen: set[str] = set()
                    staged = []
                    for row_no, c, _, _ in ok_rows:
                        k = c["natural_key"]
                        dup = existing.get(k) or ("core" if k in in_core else ("file" if k in seen else None))
                        seen.add(k)
                        staged.append((batch_id, row_no, k, c["invoice_no"], c["invoice_type"], c["invoice_ts"], c["stock_code"], c["description"],
                                       c["quantity"], c["unit_price"], c["customer_id"], c["country"], c["coerced"],
                                       "duplicate" if dup else "pending", dup))
                    cur.executemany(
                        """INSERT INTO app.ingest_rows_staging (batch_id, row_no, natural_key, invoice_no, invoice_type, invoice_ts, stock_code,
                               description, quantity, unit_price, customer_id, country, coerced, status, duplicate_of)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (batch_id, row_no) DO NOTHING""", staged)
                    cur.executemany(
                        "INSERT INTO app.ingest_rows_quarantine (batch_id, row_no, raw, reasons) VALUES (%s,%s,%s,%s) ON CONFLICT (batch_id, row_no) DO NOTHING",
                        [(batch_id, rn, Jsonb({k: _s(v)[:200] for k, v in raw.items()}), Jsonb(rs)) for rn, _, raw, rs in bad_rows])
                    done = min(start + CHUNK, total)
                    cur.execute("UPDATE app.ingest_batches SET checkpoint = %s, updated_at = now() WHERE id = %s",
                                (Jsonb({"rows_done": done, "total_rows": total, "chunk_size": CHUNK}), batch_id))
            if stop_after_rows is not None and start + CHUNK >= stop_after_rows and start + CHUNK < total:
                return batch_out(_batch(batch_id))      # interrupted: status stays 'processing', checkpoint saved
        return finalize(batch_id, actor, total)
    except IngestError as exc:
        db.execute("UPDATE app.ingest_batches SET status = 'rejected', error = %s, updated_at = now() WHERE id = %s", (exc.message[:500], batch_id))
        _event(batch_id, "rejected", actor, {"error": exc.message, **exc.extra})
        raise IngestError(exc.status, exc.message, batch_id=batch_id, **exc.extra) from exc
    except Exception as exc:  # noqa: BLE001 - keep the checkpoint so the batch can be resumed
        db.execute("UPDATE app.ingest_batches SET status = 'failed', error = %s, updated_at = now() WHERE id = %s",
                   (f"{type(exc).__name__}: {redact_text(str(exc), 120)}", batch_id))
        _event(batch_id, "failed", actor, {"error": type(exc).__name__})
        raise IngestError(500, "processing failed; the batch can be resumed", batch_id=batch_id) from exc


def finalize(batch_id: int, actor: str, total: int) -> dict:
    st = Counter({r["status"]: r["n"] for r in db.fetch_all(
        "SELECT status, count(*) AS n FROM app.ingest_rows_staging WHERE batch_id = %s GROUP BY status", (batch_id,))})
    q = db.fetch_all("SELECT reasons FROM app.ingest_rows_quarantine WHERE batch_id = %s", (batch_id,))
    reasons = Counter(r["code"] for row in q for r in row["reasons"])
    clean_coerced = db.fetch_one("""SELECT count(*) FILTER (WHERE coerced) AS coerced, count(*) FILTER (WHERE NOT coerced) AS clean
                                    FROM app.ingest_rows_staging WHERE batch_id = %s AND status <> 'duplicate'""", (batch_id,))
    rejected, dup, pending = len(q), st["duplicate"], st["pending"] + st["imported"]
    denom = total - dup
    score = round(100 * (clean_coerced["clean"] + 0.5 * clean_coerced["coerced"]) / denom, 2) if denom > 0 else 0.0
    comp = db.fetch_one("""SELECT count(*) AS n, count(*) FILTER (WHERE customer_id IS NOT NULL) AS cust,
                                  count(*) FILTER (WHERE description <> 'UNKNOWN') AS descr
                           FROM app.ingest_rows_staging WHERE batch_id = %s""", (batch_id,))
    n = max(comp["n"], 1)
    counts = {"total": total, "imported": 0, "rejected": rejected, "duplicate": dup, "pending": pending}
    quality = {"score": score, "clean_rows": clean_coerced["clean"], "coerced_rows": clean_coerced["coerced"], "quarantined_rows": rejected,
               "duplicate_rows": dup, "rejection_reasons": dict(reasons),
               "completeness_pct": {"customer_id": round(100 * comp["cust"] / n, 1), "description": round(100 * comp["descr"] / n, 1)}}
    status = "awaiting_approval" if pending > 0 else "rejected"
    error = None if pending > 0 else "no valid, non-duplicate rows to import"
    db.execute("""UPDATE app.ingest_batches SET status = %s, counts = %s, quality = %s, quality_score = %s, error = %s, updated_at = now()
                  WHERE id = %s""", (status, Jsonb(counts), Jsonb(quality), score, error, batch_id))
    _event(batch_id, "processed", actor, {"counts": counts, "quality_score": score})
    return batch_out(_batch(batch_id))


def upload(content: bytes, filename: str, source_name: str, actor: str) -> dict:
    b, replay = create_batch(content, filename, source_name, actor)
    if replay:
        return {**batch_out(b), "idempotent_replay": True}
    return {**process_batch(b["id"], actor), "idempotent_replay": False}


def _lock_batch(conn, batch_id: int) -> dict:
    """Row-lock the batch inside the caller's transaction and return its current state (concurrent callers queue here)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM app.ingest_batches WHERE id = %s FOR UPDATE", (batch_id,))
        b = cur.fetchone()
    if not b:
        raise IngestError(404, f"batch {batch_id} not found")
    return b


def approve(batch_id: int, actor: str, note: str | None = None, min_quality: float | None = None) -> dict:
    with db.app_conn() as conn, conn.transaction():
        b = _lock_batch(conn, batch_id)
        if b["status"] == "approved":
            return {**batch_out(b), "idempotent_replay": True}          # duplicate approvals are ignored
        if b["status"] != "awaiting_approval":
            raise IngestError(409, f"batch is '{b['status']}', only an 'awaiting_approval' batch can be approved")
        c = b["counts"]
        if c["total"] != c["rejected"] + c["duplicate"] + c["pending"] + c["imported"]:
            raise IngestError(409, "reconciliation does not balance; reprocess the batch")
        if min_quality is not None and float(b["quality_score"] or 0) < min_quality:
            raise IngestError(409, f"quality score {b['quality_score']} is below the required {min_quality}")
        n = conn.execute("UPDATE app.ingest_rows_staging SET status = 'imported' WHERE batch_id = %s AND status = 'pending'", (batch_id,)).rowcount
        counts = {**c, "imported": n, "pending": 0}
        conn.execute("""UPDATE app.ingest_batches SET status = 'approved', approved_by = %s, approved_at = now(), counts = %s, updated_at = now()
                        WHERE id = %s""", (actor, Jsonb(counts), batch_id))
    _event(batch_id, "approved", actor, {"imported": n, "note": note})
    return {**batch_out(_batch(batch_id)), "idempotent_replay": False,
            "core_load": {"status": "not_run", "reason": "approved rows are held in app.ingest_rows_staging (status imported); loading them "
                          "into core.* is a separate step with the database owner role (the app role has no INSERT on core)"}}


def reject(batch_id: int, actor: str, reason: str | None = None) -> dict:
    with db.app_conn() as conn, conn.transaction():
        b = _lock_batch(conn, batch_id)
        if b["status"] not in ("awaiting_approval", "failed", "processing", "received"):
            raise IngestError(409, f"batch is '{b['status']}' and cannot be rejected")
        conn.execute("UPDATE app.ingest_batches SET status = 'rejected', error = %s, updated_at = now() WHERE id = %s",
                     (redact_text(reason, 500) or "rejected by admin", batch_id))
    _event(batch_id, "rejected", actor, {"reason": reason})
    return batch_out(_batch(batch_id))


def reprocess(batch_id: int, actor: str, resume: bool = False, reason: str | None = None) -> dict:
    """Authorised (admin) re-run from the stored file. resume=True continues from the checkpoint of an interrupted
    batch; otherwise staging and quarantine are cleared and the file is validated again from row 1.
    The batch row is locked while the state is checked and claimed, so a concurrent approve/reject/reprocess gets 409."""
    with db.app_conn() as conn, conn.transaction():
        b = _lock_batch(conn, batch_id)
        if b["status"] == "approved":
            raise IngestError(409, "an approved batch cannot be reprocessed")
        if resume:
            if b["status"] not in ("processing", "failed"):
                raise IngestError(409, f"nothing to resume: batch is '{b['status']}'")
        else:
            if b["status"] == "processing":
                raise IngestError(409, "the batch is being processed; resume it or wait")
            conn.execute("DELETE FROM app.ingest_rows_staging WHERE batch_id = %s", (batch_id,))
            conn.execute("DELETE FROM app.ingest_rows_quarantine WHERE batch_id = %s", (batch_id,))
            conn.execute("UPDATE app.ingest_batches SET checkpoint = '{}', counts = '{}', quality = '{}', quality_score = NULL WHERE id = %s", (batch_id,))
        conn.execute("UPDATE app.ingest_batches SET status = 'processing', updated_at = now() WHERE id = %s", (batch_id,))
    _event(batch_id, "reprocessed", actor, {"resume": resume, "reason": reason})
    return process_batch(batch_id, actor)


def get_batch(batch_id: int, quarantine_limit: int = 50) -> dict:
    b = _batch(batch_id)
    q = db.fetch_all("SELECT row_no, raw, reasons FROM app.ingest_rows_quarantine WHERE batch_id = %s ORDER BY row_no LIMIT %s", (batch_id, quarantine_limit))
    ev = db.fetch_all("SELECT action, actor, detail, created_at FROM app.ingest_events WHERE batch_id = %s ORDER BY id", (batch_id,))
    return {**batch_out(b), "rules": RULES, "quarantine_sample": q, "events": [{**e, "created_at": _iso(e["created_at"])} for e in ev]}


def list_batches(status: str | None = None, limit: int = 50) -> list[dict]:
    rows = db.fetch_all("""SELECT * FROM app.ingest_batches WHERE (%s::text IS NULL OR status = %s::text) ORDER BY id DESC LIMIT %s""",
                        (status, status, limit))
    return [batch_out(r) for r in rows]


# ------------------------------------------------------------------ sources / quality
def sources() -> dict:
    core = db.fetch_one("""SELECT count(*) AS lines, min(invoice_date) AS first, max(invoice_date) AS last,
                                  count(DISTINCT customer_id) AS customers, count(DISTINCT stock_code) AS products FROM core.invoice_lines""")
    up = db.fetch_all("""SELECT source_name, count(*) AS batches, max(created_at) AS last_upload,
                                count(*) FILTER (WHERE status = 'awaiting_approval') AS awaiting_approval,
                                count(*) FILTER (WHERE status = 'approved') AS approved, count(*) FILTER (WHERE status IN ('rejected','failed')) AS rejected_or_failed,
                                round(avg(quality_score), 2) AS avg_quality
                         FROM app.ingest_batches GROUP BY source_name ORDER BY max(created_at) DESC""")
    return {"sources": [
        {"name": "UCI Online Retail II (core dataset)", "type": "database", "status": "loaded", "simulated": False,
         "rows": core["lines"], "date_range": [_iso(core["first"]), _iso(core["last"])], "customers": core["customers"], "products": core["products"],
         "note": "the only source analytics read from; est_unit_cost / profit are estimates, the dataset has no real costs"},
        *[{"name": r["source_name"], "type": "upload", "status": "staging", "simulated": False, "batches": r["batches"],
           "last_upload": _iso(r["last_upload"]), "awaiting_approval": r["awaiting_approval"], "approved": r["approved"],
           "rejected_or_failed": r["rejected_or_failed"], "avg_quality_score": float(r["avg_quality"]) if r["avg_quality"] is not None else None}
          for r in up]],
        "upload_limits": RULES["limits"], "accepted_formats": [".csv", ".xlsx"], "google_sheets_url_fetch": "not implemented"}


def quality() -> dict:
    c = db.fetch_one("""SELECT count(*) AS lines, count(*) FILTER (WHERE customer_id IS NULL) AS guest_lines,
                               count(*) FILTER (WHERE unit_price <= 0) AS non_positive_price_lines,
                               count(*) FILTER (WHERE invoice_type = 'cancellation') AS cancellation_lines,
                               count(*) FILTER (WHERE line_type <> 'product') AS non_product_lines,
                               min(invoice_date) AS first, max(invoice_date) AS last FROM core.invoice_lines""")
    n = max(c["lines"], 1)
    ing = db.fetch_one("""SELECT count(*) AS batches, round(avg(quality_score), 2) AS avg_score,
                                 coalesce(sum((counts->>'total')::int), 0) AS rows_total, coalesce(sum((counts->>'rejected')::int), 0) AS rows_rejected,
                                 coalesce(sum((counts->>'duplicate')::int), 0) AS rows_duplicate, coalesce(sum((counts->>'imported')::int), 0) AS rows_imported,
                                 coalesce(sum((counts->>'pending')::int), 0) AS rows_pending
                          FROM app.ingest_batches WHERE status NOT IN ('received', 'processing')""")
    return {"core_dataset": {"lines": c["lines"], "date_range": [_iso(c["first"]), _iso(c["last"])],
                             "guest_checkout_pct": round(100 * c["guest_lines"] / n, 2), "non_positive_price_lines": c["non_positive_price_lines"],
                             "cancellation_lines": c["cancellation_lines"], "non_product_lines": c["non_product_lines"],
                             "note": "guest checkout, cancellations and non-product lines are kept and handled by the analytics views"},
            "ingestion": {"batches": ing["batches"], "avg_quality_score": float(ing["avg_score"]) if ing["avg_score"] is not None else None,
                          "rows": {"total": int(ing["rows_total"]), "imported": int(ing["rows_imported"]), "pending": int(ing["rows_pending"]),
                                   "rejected": int(ing["rows_rejected"]), "duplicate": int(ing["rows_duplicate"])}},
            "rules": RULES}
