"""Agent tools: one implementation used by the built-in agent and (over HTTP) by the n8n agent."""
from __future__ import annotations

import json
import re
from pathlib import Path

from app.core import db
from app.services.reliability.redact import redact_text
from app.ml import churn as churn_ml
from app.services import kpis, rag, schema_catalog
from app.services.query_runner import QueryContext, run_query, to_jsonable

PROMPT_FILE = Path(__file__).resolve().parents[3] / "prompts" / "agent_system_prompt.md"
_FALLBACK_PROMPT = Path(__file__).resolve().parents[1] / "agent" / "agent_system_prompt.md"


def system_prompt() -> str:
    for p in (PROMPT_FILE, _FALLBACK_PROMPT):
        if p.exists():
            return p.read_text(encoding="utf-8")
    raise FileNotFoundError("agent_system_prompt.md not found")


TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "get_schema", "description": "Allowed analytics views, columns, metric formulas and rules.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_docs", "description": "Search business documentation (definitions, glossary, calendar, SQL examples).",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "run_sql", "description": "Run ONE read-only PostgreSQL SELECT on the analytics views. Max 100 rows, 5 s.",
        "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}},
    {"type": "function", "function": {
        "name": "forecast", "description": "ML forecast of daily revenue (GBP) or units for the next N days (1-90; days 57-90 are extrapolated and labelled).",
        "parameters": {"type": "object", "properties": {"target": {"type": "string", "enum": ["revenue", "units"]},
                                                        "horizon_days": {"type": "integer"}}, "required": ["target"]}}},
    {"type": "function", "function": {
        "name": "churn_risk", "description": "Customers most likely to stop buying in the next 90 days, with drivers.",
        "parameters": {"type": "object", "properties": {"top_n": {"type": "integer"},
                                                        "risk_level": {"type": "string", "enum": ["risk", "amber", "healthy"]},
                                                        "country": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "anomalies", "description": "Recently detected KPI anomalies (spikes/drops) with drivers.",
        "parameters": {"type": "object", "properties": {"days": {"type": "integer"}, "metric": {"type": "string"}},
                       "required": []}}},
    {"type": "function", "function": {
        "name": "explain_customer", "description": "SHAP explanation of one customer's churn score.",
        "parameters": {"type": "object", "properties": {"customer_id": {"type": "string"}}, "required": ["customer_id"]}}},
]


# ------------------------------------------------------------------ implementations (also used by HTTP routes)
def tool_forecast(target: str = "revenue", horizon_days: int = 30) -> dict:
    from app.ml import forecast
    r = forecast.forecast(target if target in ("revenue", "units") else "revenue", int(horizon_days or 30))
    r.pop("history", None)
    return r


def tool_churn(top_n: int = 10, risk_level: str | None = None, country: str | None = None) -> dict:
    res = kpis.customers(risk_level=risk_level or None, country=country or None, sort="risk", limit=max(1, min(int(top_n or 10), 50)))
    items = [{"customer_id": c["customer_id"], "country": c["country"], "churn_probability": round(c["churn_probability"], 3),
              "risk_level": c["risk_level"], "lifetime_revenue": c["revenue"], "orders": c["orders"],
              "last_order": c["last_order"], "top_drivers": [f"{d['label']}: {d['value']} ({d['effect']})" for d in c["top_drivers"]]}
             for c in res["items"]]
    return {"snapshot_date": res["summary"]["snapshot_date"], "definition": "probability of no order in the next 90 days",
            "levels": res["summary"]["levels"], "customers": items}


def tool_anomalies(days: int = 30, metric: str | None = None) -> dict:
    b = kpis.data_bounds()
    rows = db.fetch_all(
        """SELECT alert_date, metric, scope, direction, round(deviation_pct::numeric, 1) AS deviation_pct, severity, facts,
                  explanation, known_event
           FROM app.anomaly_alerts WHERE alert_key NOT LIKE 'TEST|%%' AND alert_date > %s::date - %s::int
             AND (%s::text IS NULL OR metric = %s::text)
           ORDER BY alert_date DESC, abs(robust_z) DESC LIMIT 20""",
        (b["last_complete"], int(days or 30), metric or None, metric or None))
    return {"as_of": str(b["last_complete"]), "alerts": [{k: to_jsonable(v) for k, v in r.items()} for r in rows]}


def tool_explain_customer(customer_id: str) -> dict:
    cid = re.sub(r"\D", "", str(customer_id))[:10]
    rows = db.fetch_all("""SELECT snapshot_date, churn_probability, risk_level, top_drivers FROM app.churn_scores
                           WHERE customer_id = %s ORDER BY snapshot_date""", (cid,))
    if not rows:
        return {"customer_id": cid, "found": False, "message": "No churn score for this customer (guest or unknown id)."}
    last = rows[-1]
    return {"customer_id": cid, "found": True, "snapshot_date": str(last["snapshot_date"]),
            "churn_probability": round(last["churn_probability"], 3), "risk_level": last["risk_level"],
            "drivers": last["top_drivers"], "risk_trend": [{"date": str(r["snapshot_date"]), "p": round(r["churn_probability"], 3)} for r in rows],
            "model": "XGBoost, TreeSHAP contributions in log-odds; positive = raises churn risk",
            "feature_meanings": {k: v[0] for k, v in churn_ml.LABELS.items()}}


def execute_tool(name: str, args: dict, ctx: QueryContext) -> dict:
    try:
        if name == "get_schema":
            return {"schema": schema_catalog.compact_schema_text()}
        if name == "search_docs":
            return rag.search(args.get("query", ""))
        if name == "run_sql":
            r = run_query(args.get("sql", ""), ctx)
            if r.get("ok"):  # keep the LLM context small
                r = {**r, "rows": r["rows"][:50], "note": "showing up to 50 rows to the model" if r["row_count"] > 50 else None}
            return r
        if name == "forecast":
            return tool_forecast(args.get("target", "revenue"), args.get("horizon_days", 30))
        if name == "churn_risk":
            return tool_churn(args.get("top_n", 10), args.get("risk_level"), args.get("country"))
        if name == "anomalies":
            return tool_anomalies(args.get("days", 30), args.get("metric"))
        if name == "explain_customer":
            return tool_explain_customer(args.get("customer_id", ""))
        return {"error": f"unknown tool {name}"}
    except Exception as exc:  # noqa: BLE001 - tool errors go back to the model, never crash the loop
        return {"error": redact_text(f"{type(exc).__name__}: {exc}", 300)}


def tool_result_json(result: dict) -> str:
    return json.dumps(result, default=str)[:12000]
