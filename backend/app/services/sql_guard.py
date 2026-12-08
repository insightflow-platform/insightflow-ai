"""SQL guard: decides whether agent-written SQL may run, using a real SQL parser (sqlglot).

Rules (all must pass):
  1. exactly one statement, at most MAX_SQL_LENGTH characters
  2. the statement is a SELECT (or UNION / INTERSECT / EXCEPT of SELECTs); WITH is allowed
  3. no write or DDL node anywhere in the tree (INSERT/UPDATE/DELETE/MERGE/CREATE/DROP/ALTER/
     TRUNCATE/GRANT/COPY/SELECT INTO/ FOR UPDATE / commands), including inside CTEs
  4. every table is an allowed analytics view (optionally qualified as analytics.<view>)
  5. no personal-data column or table is referenced
  6. every function not modelled by the parser must be on an allowlist (blocks pg_sleep,
     pg_read_file, dblink, lo_import, set_config, ...)
  7. a row cap is applied: LIMIT min(requested, MAX_ROWS + 1) so truncation can be detected

The SQL that runs is regenerated from the validated syntax tree, so what executes is exactly
what was checked (no parser-differential tricks with comments or quoting).
Defence in depth around it: read-only DB role, READ ONLY transaction, statement_timeout.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

import logging

logging.getLogger("sqlglot").setLevel(logging.ERROR)

ALLOWED_TABLES = {
    "sales", "cancellations", "service_lines", "products", "customers", "daily_kpis",
    "calendar_events", "customer_churn_risk",
}
PERSONAL_COLUMNS = {
    "full_name", "first_name", "last_name", "name", "email", "email_address", "phone", "phone_number", "mobile",
    "address", "street", "postcode", "zip", "national_id", "passport", "password", "password_hash", "contact",
    "manager_name", "manager_phone", "date_of_birth", "birth_date", "ip_address",
}
PERSONAL_TABLES = {"customer_contacts", "contacts", "app_users", "users"}

# Postgres functions that sqlglot parses as "Anonymous" but are safe for analytics
SAFE_ANONYMOUS_FUNCTIONS = {
    "date_part", "to_date", "to_timestamp", "make_date", "make_interval", "age", "justify_interval", "justify_days",
    "date", "isodow", "isoyear", "initcap", "split_part", "btrim", "char_length", "character_length",
    "regexp_replace", "regexp_match", "translate", "strpos", "position", "reverse",
    "string_agg", "array_agg", "array_length", "unnest", "percentile_disc", "mode", "width_bucket", "trunc", "sign",
    "ln", "log", "exp", "power", "sqrt", "cbrt", "div", "mod", "ceiling", "ntile", "cume_dist", "percent_rank",
    "regr_slope", "regr_intercept", "regr_r2", "corr", "covar_pop", "covar_samp", "stddev_pop", "stddev_samp",
    "var_pop", "var_samp", "bool_and", "bool_or", "every", "nullif", "greatest", "least", "generate_series",
    "date_bin", "to_number", "concat_ws", "left", "right", "abs", "round", "floor", "ceil", "md5", "numeric",
    "float8", "int4", "int8", "text", "extract", "random_normal", "array_to_string", "jsonb_build_object",
    "json_build_object", "jsonb_agg", "json_agg", "first_value", "last_value", "nth_value", "lag", "lead",
    "row_number", "rank", "dense_rank", "median", "quantile", "now", "current_date",
}
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, n) for n in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable", "Grant",
        "Revoke", "Copy", "Command", "Into", "Lock", "Set", "Use", "Transaction", "Commit", "Rollback",
        "Analyze", "Pragma", "LoadData", "Refresh", "Cache", "Uncache", "Describe", "Kill", "Comment",
    ) if hasattr(exp, n)
)
# typed sqlglot functions that can blow up the response size (repeat, lpad, format with a huge width)
PAYLOAD_FUNCTIONS: tuple[type[exp.Expression], ...] = tuple(getattr(exp, n) for n in ("Repeat", "Pad", "Format") if hasattr(exp, n))
WRITE_WORDS = re.compile(r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|merge|vacuum|call|do)\b", re.I)
DATE_COLUMNS = {"invoice_date", "invoice_ts", "kpi_date", "first_invoice_date", "snapshot_date", "start_date", "end_date"}


class GuardError(Exception):
    """SQL rejected. `reason` is a stable code for the audit log; `message` goes back to the agent."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason, self.message = reason, message


@dataclass
class GuardResult:
    sql: str                       # SQL to execute (regenerated, row-capped)
    tables: list[str]
    data_period: dict = field(default_factory=dict)


def _strip_schema(table: exp.Table) -> tuple[str, str]:
    return (table.db or "").lower(), (table.name or "").lower()


def _cte_in_scope(table: exp.Table, name: str) -> bool:
    """True only if a WITH clause on an ENCLOSING query defines `name` (CTE names are lexically scoped:
    a CTE inside a subquery must not whitelist the same name used as a real table elsewhere)."""
    node = table.parent
    while node is not None:
        with_ = (node.args.get("with_") or node.args.get("with")) if isinstance(node, exp.Expression) else None
        if with_ is not None and any(c.alias_or_name.lower() == name for c in with_.expressions):
            return True
        node = node.parent
    return False


def validate_sql(sql: str, max_rows: int = 100, max_length: int = 4000) -> GuardResult:
    if not sql or not sql.strip():
        raise GuardError("empty", "SQL is empty.")
    if len(sql) > max_length:
        raise GuardError("too_long", f"SQL is longer than {max_length} characters; simplify the query.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as exc:
        raise GuardError("parse_error", f"SQL could not be parsed: {str(exc).splitlines()[0][:300]}") from exc
    if len(statements) != 1:
        raise GuardError("multiple_statements", "Exactly one SQL statement is allowed (no ';' separated batches).")
    root = statements[0]

    if isinstance(root, FORBIDDEN_NODES) or not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        kind = type(root).__name__.upper()
        if isinstance(root, exp.Command) or WRITE_WORDS.search(sql.split(None, 1)[0] if sql.split() else ""):
            raise GuardError("write_attempt", f"Only SELECT queries are allowed; '{kind}' statements are blocked and logged.")
        raise GuardError("not_select", f"Only SELECT queries are allowed (got {kind}).")
    for node in root.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError("write_attempt", f"'{type(node).__name__.upper()}' is not allowed inside a query; only reads are permitted.")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise GuardError("write_attempt", "Row locking (FOR UPDATE / FOR SHARE) is not allowed.")

    # tables
    for c in root.find_all(exp.CTE):
        cname = c.alias_or_name.lower()
        if cname.startswith("pg_") or cname in ALLOWED_TABLES or cname in PERSONAL_TABLES:
            raise GuardError("table_not_allowed", f"CTE name '{cname}' shadows a table name; choose another name.")
    tables: list[str] = []
    for t in root.find_all(exp.Table):
        if isinstance(t.this, exp.Func):  # table function, e.g. generate_series(...)
            continue
        schema, name = _strip_schema(t)
        if t.catalog:
            raise GuardError("table_not_allowed", f"Cross-database reference '{t.sql()}' is not allowed.")
        if not schema and _cte_in_scope(t, name):
            continue
        if name in PERSONAL_TABLES:
            raise GuardError("personal_data", f"Table '{name}' contains personal data and is not available.")
        if schema not in ("", "analytics") or name not in ALLOWED_TABLES:
            raise GuardError("table_not_allowed",
                             f"Table '{t.sql()}' is not allowed. Allowed: {', '.join(sorted(ALLOWED_TABLES))}.")
        tables.append(name)

    # personal-data columns
    for col in root.find_all(exp.Column):
        if col.name.lower() in PERSONAL_COLUMNS:
            raise GuardError("personal_data",
                             f"Column '{col.name}' is personal data. Names, e-mails and phone numbers are not available.")

    # functions
    for fn in root.find_all(exp.Func):
        if isinstance(fn, PAYLOAD_FUNCTIONS):
            raise GuardError("function_not_allowed", f"Function '{fn.sql_name().lower()}' is not allowed (unbounded output size).")
        if isinstance(fn, exp.Anonymous):
            fname = (fn.name or "").lower()
            if fname not in SAFE_ANONYMOUS_FUNCTIONS:
                raise GuardError("function_not_allowed", f"Function '{fname}' is not allowed in analytics queries.")

    # row cap (applied on the syntax tree so ORDER BY is respected)
    cap = max_rows + 1
    if isinstance(root, exp.Select):
        limit = root.args.get("limit")
        current = None
        if limit is not None:
            expr = limit.expression if hasattr(limit, "expression") else None
            if isinstance(expr, exp.Literal) and expr.is_int:
                current = int(expr.this)
        if current is None or current > cap:
            root = root.limit(cap, copy=False)
        final = root
    else:
        final = exp.select("*").from_(root.subquery("q")).limit(cap)

    return GuardResult(sql=final.sql(dialect="postgres", comments=False), tables=sorted(set(tables)), data_period=infer_data_period(root))


# ------------------------------------------------------------------ data period
def _literal_date(node: exp.Expression) -> dt.date | None:
    if isinstance(node, exp.Cast):
        node = node.this
    if isinstance(node, (exp.Literal,)) and node.is_string:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", node.this)
        if m:
            try:
                return dt.date(int(m[1]), int(m[2]), int(m[3]))
            except ValueError:
                return None
    if isinstance(node, (exp.TsOrDsToDate, exp.StrToDate, exp.Date)) and node.this is not None:
        return _literal_date(node.this)
    return None


def _is_date_col(node: exp.Expression) -> bool:
    if isinstance(node, exp.Cast):
        node = node.this
    return isinstance(node, exp.Column) and node.name.lower() in DATE_COLUMNS


def infer_data_period(root: exp.Expression) -> dict:
    """Best-effort date range from WHERE/HAVING filters on date columns.

    Returns {} when no explicit filter is found; the caller then reports the full data coverage.
    """
    lo: list[dt.date] = []
    hi: list[dt.date] = []      # inclusive upper bounds
    years: set[int] = set()
    months: set[int] = set()
    for node in root.walk():
        if isinstance(node, exp.Between) and _is_date_col(node.this):
            a, b = _literal_date(node.args["low"]), _literal_date(node.args["high"])
            if a:
                lo.append(a)
            if b:
                hi.append(b)
        elif isinstance(node, (exp.GTE, exp.GT, exp.LT, exp.LTE, exp.EQ)):
            left, right = node.left, node.right
            if _is_date_col(right) and not _is_date_col(left):
                left, right = right, left
                node = {exp.GTE: exp.LTE, exp.GT: exp.LT, exp.LT: exp.GT, exp.LTE: exp.GTE}.get(type(node), type(node))(this=left, expression=right)
            if _is_date_col(left):
                d = _literal_date(right)
                if d is None:
                    continue
                if isinstance(node, (exp.GTE, exp.GT)):
                    lo.append(d)
                elif isinstance(node, exp.LT):
                    hi.append(d - dt.timedelta(days=1))
                elif isinstance(node, exp.LTE):
                    hi.append(d)
                else:
                    lo.append(d); hi.append(d)
            elif isinstance(node, exp.EQ):
                # EXTRACT(YEAR|MONTH FROM date_col) = n   /  DATE_TRUNC('month', date_col) = 'yyyy-mm-01'
                if isinstance(left, exp.Extract) and _is_date_col(left.expression) and isinstance(right, exp.Literal):
                    unit = left.this.name.lower() if isinstance(left.this, (exp.Var, exp.Identifier)) else str(left.this).lower()
                    try:
                        val = int(float(right.this))
                    except ValueError:
                        continue
                    (years if unit.startswith("year") else months if unit.startswith("month") else set()).add(val)
                elif isinstance(left, (exp.TimestampTrunc, exp.DateTrunc)) and _is_date_col(left.this):
                    d = _literal_date(right)
                    unit = str(left.args.get("unit").this if left.args.get("unit") is not None else "").lower()
                    if d and unit.startswith("month"):
                        nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
                        lo.append(d); hi.append(nxt - dt.timedelta(days=1))
                    elif d and unit.startswith("year"):
                        lo.append(d); hi.append(dt.date(d.year, 12, 31))
    if years and not lo and not hi:
        y0, y1 = min(years), max(years)
        if months and len(years) == 1:
            m0, m1 = min(months), max(months)
            end = (dt.date(y1, m1, 28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
            return {"start": dt.date(y0, m0, 1).isoformat(), "end": end.isoformat(), "source": "sql_filter"}
        return {"start": dt.date(y0, 1, 1).isoformat(), "end": dt.date(y1, 12, 31).isoformat(), "source": "sql_filter"}
    if lo or hi:
        return {"start": min(lo).isoformat() if lo else None, "end": max(hi).isoformat() if hi else None, "source": "sql_filter"}
    return {}
