"""What the agent is allowed to know about the database: views, columns, meanings, metric rules.

This module is the single source of truth: docs/business/data_dictionary.md is generated
from it (backend/scripts/build_docs.py), and the RAG index is built from that document.
"""
from __future__ import annotations

from app.core import db

DATASET = {
    "name": "UCI Online Retail II",
    "description": ("A UK-based online retailer of all-occasion gift-ware (many customers are wholesalers). "
                    "Invoices from 2009-12-01 to 2011-12-09 (the last day is partial, until 12:50). Currency: GBP (£). "
                    "No trading on Saturdays (a handful of exceptions) or during the Christmas and Easter closures."),
    "license": "CC BY 4.0, Chen, D. (2012), UCI Machine Learning Repository",
}

VIEWS: dict[str, dict] = {
    "sales": {
        "description": "One row per PRODUCT line on a sales invoice. THE source for revenue, units, product, "
                       "customer and country analysis. Excludes cancellations, postage, fees and zero-price lines.",
        "columns": {
            "line_id": "unique line id", "invoice_no": "invoice number (an order)",
            "invoice_ts": "invoice timestamp, UK local time", "invoice_date": "invoice date",
            "customer_id": "customer id; NULL = guest checkout (~22% of lines)",
            "country": "customer country as recorded on the invoice",
            "market": "'United Kingdom' | 'Europe' | 'Rest of World'",
            "stock_code": "product code", "description": "product name", "product_family": "derived product family",
            "quantity": "units on the line (always > 0)", "unit_price": "price per unit, GBP",
            "revenue": "quantity * unit_price, GBP",
            "est_cost": "ESTIMATED cost, GBP (simulated: the dataset has no costs)",
            "est_profit": "ESTIMATED profit = revenue - est_cost (simulated)",
        },
    },
    "cancellations": {
        "description": "One row per cancelled/returned product line (C-prefixed invoices). quantity and "
                       "cancelled_value are POSITIVE numbers.",
        "columns": {
            "line_id": "unique line id", "invoice_no": "cancellation invoice number (starts with C)",
            "invoice_ts": "timestamp", "invoice_date": "date", "customer_id": "customer id (NULL = guest)",
            "country": "country", "market": "market", "stock_code": "product code", "description": "product name",
            "product_family": "product family", "quantity": "units cancelled (positive)",
            "unit_price": "price per unit", "cancelled_value": "value cancelled, GBP (positive)",
        },
    },
    "service_lines": {
        "description": "Non-product lines: postage (POST, DOT, C2), fees (bank, Amazon), manual adjustments, discounts.",
        "columns": {
            "line_id": "id", "invoice_no": "invoice", "invoice_type": "'sale' | 'cancellation' | 'adjustment'",
            "invoice_date": "date", "customer_id": "customer", "country": "country", "market": "market",
            "stock_code": "code", "line_type": "'postage' | 'fee' | 'manual' | 'discount' | 'other'",
            "quantity": "quantity", "unit_price": "unit price", "line_amount": "amount, GBP (negative when refunded)",
        },
    },
    "products": {
        "description": "Product catalogue (one row per stock code).",
        "columns": {"stock_code": "product code", "description": "product name",
                    "product_family": "derived family, e.g. 'Kitchen & Dining', 'Home Decor', 'Christmas & Seasonal'",
                    "is_product": "false for postage/fees/manual codes"},
    },
    "customers": {
        "description": "Registered customers (no personal data: names, e-mails and phones are not available).",
        "columns": {"customer_id": "customer id", "country": "main country", "market": "market",
                    "first_invoice_date": "date of the first invoice (acquisition date)"},
    },
    "daily_kpis": {
        "description": "Pre-aggregated daily totals for product sales (fast). Use for daily/weekly/monthly totals.",
        "columns": {"kpi_date": "date", "revenue": "product revenue, GBP", "net_revenue": "revenue - cancelled_value",
                    "est_profit": "estimated profit (simulated cost)", "orders": "distinct sales invoices",
                    "customers": "distinct registered customers", "units": "units sold",
                    "avg_order_value": "revenue / orders", "cancelled_value": "value cancelled that day",
                    "cancelled_invoices": "cancellation invoices", "new_customers": "customers whose first invoice was that day"},
    },
    "calendar_events": {
        "description": "UK bank holidays, trading closures and seasons (explain dips and peaks).",
        "columns": {"start_date": "start", "end_date": "end", "event_name": "name",
                    "event_type": "'uk_bank_holiday' | 'closure' | 'season' | 'data'", "description": "details"},
    },
    "customer_churn_risk": {
        "description": "Latest churn-model scores (probability the customer buys nothing in the next 90 days).",
        "columns": {"customer_id": "customer", "snapshot_date": "scoring date", "churn_probability": "0-1",
                    "risk_level": "'healthy' (<0.55) | 'amber' (0.55-0.78) | 'risk' (>=0.78)", "model_version": "model"},
    },
}

METRICS = [
    ("Revenue", "SUM(revenue) FROM sales", "Product revenue in GBP. Excludes postage, fees and cancellations."),
    ("Net revenue", "SUM(revenue) from sales minus SUM(cancelled_value) from cancellations (same period)",
     "Or SUM(net_revenue) FROM daily_kpis."),
    ("Orders", "COUNT(DISTINCT invoice_no) FROM sales", "Number of sales invoices."),
    ("Average order value (AOV)", "SUM(revenue) / COUNT(DISTINCT invoice_no) FROM sales", ""),
    ("Units", "SUM(quantity) FROM sales", ""),
    ("Active customers", "COUNT(DISTINCT customer_id) FROM sales WHERE customer_id IS NOT NULL", "Guests are not counted."),
    ("New customers", "COUNT(*) FROM customers WHERE first_invoice_date in period", ""),
    ("Cancellation rate", "SUM(cancelled_value) / SUM(revenue) for the same period", "Value based, as a percentage."),
    ("Estimated profit", "SUM(est_profit) FROM sales", "SIMULATED cost; always label as an estimate."),
    ("Estimated margin", "SUM(est_profit) / SUM(revenue)", "SIMULATED; label as an estimate."),
    ("Growth %", "(current - previous) / previous * 100", "NULL when previous is 0."),
    ("Repeat customer", "customer with 2+ distinct sales invoices", ""),
]

RULES = [
    "Use only the views listed here. Unqualified names resolve to the analytics schema.",
    "Revenue questions use the sales view (or daily_kpis for daily totals); never add cancellations into revenue.",
    "Dates are invoice dates in UK local time. 'Last month' / 'this year' are relative to the LAST DATA DATE "
    "(2011-12-09), not today's date. The most recent complete month is November 2011.",
    "December 2011 is partial (to 2011-12-09). Say so when it appears in a result.",
    "Profit and margin are estimates from simulated costs; always say 'estimated'.",
    "Customer-level questions must ignore NULL customer_id (guest checkouts).",
    "Return at most 100 rows; aggregate whenever possible. Round money to 2 decimals.",
]


def get_schema(include_live_columns: bool = True) -> dict:
    out = {"dataset": DATASET, "views": VIEWS, "metrics": [{"name": n, "formula": f, "note": x} for n, f, x in METRICS],
           "rules": RULES}
    if include_live_columns:
        rows = db.fetch_all(
            """SELECT table_name, column_name, data_type FROM information_schema.columns
               WHERE table_schema = 'analytics' ORDER BY table_name, ordinal_position""")
        types: dict[str, dict[str, str]] = {}
        for r in rows:
            types.setdefault(r["table_name"], {})[r["column_name"]] = r["data_type"]
        # materialized views are not in information_schema.columns
        mv = db.fetch_all(
            """SELECT a.attname AS column_name, format_type(a.atttypid, a.atttypmod) AS data_type
               FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = 'analytics' AND c.relname = 'daily_kpis' AND a.attnum > 0 AND NOT a.attisdropped
               ORDER BY a.attnum""")
        types["daily_kpis"] = {r["column_name"]: r["data_type"] for r in mv}
        out["column_types"] = types
    return out


def compact_schema_text() -> str:
    """Token-efficient schema for the LLM (about 1.2k tokens)."""
    s = get_schema(include_live_columns=True)
    lines = [f"DATASET: {DATASET['description']}", "", "VIEWS (schema analytics):"]
    for name, v in VIEWS.items():
        types = s["column_types"].get(name, {})
        cols = ", ".join(f"{c} {types.get(c, '')}".strip() + (f" -- {d}" if d else "") for c, d in v["columns"].items())
        lines.append(f"- {name}: {v['description']}\n  columns: {cols}")
    lines += ["", "METRICS:"] + [f"- {n}: {f}" + (f" ({x})" if x else "") for n, f, x in METRICS]
    lines += ["", "RULES:"] + [f"- {r}" for r in RULES]
    return "\n".join(lines)
