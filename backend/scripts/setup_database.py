"""Create the schema, load the cleaned dataset and apply least-privilege roles.

Usage (from the repo root):
    python backend/scripts/setup_database.py            # schema + data + roles
    python backend/scripts/setup_database.py --skip-data

Environment (see .env.example):
    ADMIN_DATABASE_URL     owner connection (Supabase: the `postgres` user, session pooler, port 5432)
    READONLY_DB_PASSWORD   password to set for insightflow_readonly
    APP_DB_PASSWORD        password to set for insightflow_app
    N8N_DB_PASSWORD        password to set for insightflow_n8n
"""
from __future__ import annotations

import argparse
import gzip
import os
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql

REPO = Path(__file__).resolve().parents[2]
DB_DIR = REPO / "database"
CLEAN = REPO / "data" / "cleaned"

# load order respects foreign keys; columns match data/prepare_data.py output
TABLES = [
    ("core.products", "products", ["stock_code", "description", "is_product", "product_family", "est_cost_ratio"]),
    ("core.customers", "customers", ["customer_id", "country", "first_invoice_date"]),
    ("core.customer_contacts", "customer_contacts", ["customer_id", "full_name", "email", "phone"]),
    ("core.invoice_lines", "invoice_lines", ["line_id", "invoice_no", "invoice_type", "invoice_ts", "invoice_date",
                                             "customer_id", "country", "market", "stock_code", "line_type", "quantity",
                                             "unit_price", "line_amount", "est_unit_cost"]),
    ("core.calendar_events", "calendar_events", ["start_date", "end_date", "event_name", "event_type", "description"]),
]
ROLE_PASSWORDS = {"insightflow_readonly": "READONLY_DB_PASSWORD", "insightflow_app": "APP_DB_PASSWORD",
                  "insightflow_n8n": "N8N_DB_PASSWORD"}


def run_sql_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8"))
    print(f"  applied {path.relative_to(REPO)}")


def load_table(conn: psycopg.Connection, table: str, file: str, cols: list[str]) -> int:
    src = CLEAN / f"{file}.csv.gz"
    with gzip.open(src, "rt", encoding="utf-8") as fh:
        header = fh.readline().strip().split(",")
        if header != cols:
            raise SystemExit(f"{src.name}: header {header} != expected {cols}")
        copy_sql = sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT csv)").format(
            sql.SQL(table), sql.SQL(", ").join(sql.Identifier(c) for c in cols))
        with conn.cursor() as cur, cur.copy(copy_sql) as cp:
            while chunk := fh.read(1 << 20):
                cp.write(chunk)
    return conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.SQL(table))).fetchone()[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-data", action="store_true")
    args = ap.parse_args()
    url = os.environ.get("ADMIN_DATABASE_URL")
    if not url:
        sys.exit("ADMIN_DATABASE_URL is not set")
    t0 = time.time()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SET statement_timeout = 0")
        print("1/4 schema")
        run_sql_file(conn, DB_DIR / "schema.sql")
        for mig in sorted((DB_DIR / "migrations").glob("*.sql")):   # idempotent, applied in name order
            run_sql_file(conn, mig)
        if not args.skip_data:
            print("2/4 data")
            with conn.transaction():
                conn.execute("TRUNCATE core.invoice_lines, core.customer_contacts, core.customers, core.products, "
                             "core.calendar_events RESTART IDENTITY CASCADE")
                for table, file, cols in TABLES:
                    n = load_table(conn, table, file, cols)
                    print(f"  {table:<24} {n:>9,} rows")
            conn.execute("REFRESH MATERIALIZED VIEW analytics.daily_kpis")
            conn.execute("ANALYZE")
        print("3/4 roles and grants")
        run_sql_file(conn, DB_DIR / "security.sql")
        print("4/4 role passwords")
        for role, env in ROLE_PASSWORDS.items():
            pw = os.environ.get(env)
            if pw:
                conn.execute(sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(pw)))
                print(f"  {role}: login enabled")
            else:
                print(f"  {role}: {env} not set, left as NOLOGIN")
    print(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
