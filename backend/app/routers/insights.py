"""Dashboard, ML predictions, customers, anomalies, reports, automation and evaluation endpoints."""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from psycopg.types.json import Jsonb

from app.agent import tools
from app.core import db
from app.core.config import get_settings
from app.core.security import Principal, get_principal, require_admin
from app.ml import artifacts, registry
from app.models import (AnomalyPatchIn, AnomalyRunIn, AutomationRunIn, ChurnIn, DeliveryIn, EvalScoreIn, ExplainIn,
                        ForecastIn, ReportIn)
from app.services import anomaly_service, cache, kpis
from app.services.query_runner import to_jsonable
from app.services.reliability.redact import redact_text

router = APIRouter()
EVAL_FILE = Path(__file__).resolve().parents[2] / "tests" / "eval" / "business_questions.json"


def _j(rows):
    return [{k: to_jsonable(v) for k, v in r.items()} for r in rows]


# --------------------------------------------------------------- dashboard
@router.get("/dashboard/summary", tags=["dashboard"])
def dashboard(period: str = Query("last_30d", pattern="^(last_7d|last_30d|last_90d|last_365d|ytd|all)$"),
              month: str | None = Query(None, pattern=r"^(2009|201[01])-(0[1-9]|1[0-2])$"), _: Principal = Depends(get_principal)):
    return kpis.dashboard(period, month)


# --------------------------------------------------------------- ML
@router.post("/predict/forecast", tags=["ml"])
def predict_forecast(body: ForecastIn, _: Principal = Depends(get_principal)):
    try:
        return tools.tool_forecast(body.target, body.horizon or body.horizon_days)
    except registry.PredictionUnavailable as exc:
        raise HTTPException(503, detail={"status": "prediction_unavailable", "model": exc.model, "reasons": exc.reasons}) from exc


@router.get("/ml/forecast", tags=["ml"])
def ml_forecast(target: str = Query("revenue", pattern="^(revenue|units)$"), horizon_days: int = Query(30, ge=1, le=90),
                _: Principal = Depends(get_principal)):
    from app.ml import forecast
    return forecast.forecast(target, horizon_days)


@router.post("/predict/churn", tags=["ml"])
def predict_churn(body: ChurnIn, _: Principal = Depends(get_principal)):
    return tools.tool_churn(body.top_n, body.risk_level, body.country)


@router.post("/explain", tags=["ml"])
def explain(body: ExplainIn, _: Principal = Depends(get_principal)):
    if body.model == "churn":
        if not body.customer_id:
            meta = artifacts.load_meta("churn") or {}
            return {"model": "churn", "global_importance": meta.get("evaluation", {}).get("shap_importance", [])}
        return tools.tool_explain_customer(body.customer_id)
    meta = artifacts.load_meta(f"forecast_{body.target}") or {}
    return {"model": f"forecast_{body.target}", "global_importance": meta.get("evaluation", {}).get("shap_importance", []),
            "note": "Mean |SHAP| (TreeSHAP) on the out-of-time backtest; values are in units of the level-ratio target."}


@router.get("/ml/models", tags=["ml"])
def ml_models(_: Principal = Depends(get_principal)):
    out = {}
    for name in ("forecast_revenue", "forecast_units", "churn"):
        m = artifacts.load_meta(name)
        if m:
            out[name] = {"version": m["version"], "trained_through": m.get("trained_through"),
                         "trained_snapshots": m.get("trained_snapshots"), "train_rows": m.get("train_rows"),
                         "params": m.get("params"), "evaluation": m.get("evaluation")}
    reg = db.fetch_one("SELECT version, trained_at, metrics FROM app.model_registry WHERE model_name = 'anomaly_detector' AND is_active")
    if reg:
        out["anomaly_detector"] = {"version": reg["version"], "trained_at": reg["trained_at"].isoformat(), "evaluation": reg["metrics"]}
    return out


_retrain_state = {"running": False, "last": None}


def _retrain_job():
    from app.ml.pipeline import train_all
    _retrain_state["running"] = True
    t0 = time.time()
    try:
        rep = train_all(backfill_alerts=False)
        _retrain_state["last"] = {"status": "success", "finished": dt.datetime.now(dt.UTC).isoformat(),
                                  "duration_s": round(time.time() - t0, 1), "churn_auc": rep["churn"]["test"]["xgboost"]["roc_auc"]}
    except Exception as exc:  # noqa: BLE001
        _retrain_state["last"] = {"status": "error", "error": redact_text(f"{type(exc).__name__}: {exc}", 500)}
    finally:
        _retrain_state["running"] = False
        cache.clear()


@router.post("/ml/retrain", tags=["ml"])
def ml_retrain(bg: BackgroundTasks, _: Principal = Depends(require_admin)):
    if _retrain_state["running"]:
        return {"status": "already_running"}
    bg.add_task(_retrain_job)
    return {"status": "started", "previous": _retrain_state["last"]}


@router.get("/ml/retrain/status", tags=["ml"])
def ml_retrain_status(_: Principal = Depends(get_principal)):
    return _retrain_state


# --------------------------------------------------------------- customers
@router.get("/customers", tags=["customers"])
def customers(risk_level: str | None = Query(None, pattern="^(risk|amber|healthy)$"), country: str | None = None,
              search: str | None = Query(None, max_length=20), min_revenue: float = 0,
              sort: str = Query("risk", pattern="^(risk|revenue|recent)$"), limit: int = Query(60, ge=1, le=200),
              offset: int = Query(0, ge=0), _: Principal = Depends(get_principal)):
    return kpis.customers(risk_level, country, search, min_revenue, sort, limit, offset)


# --------------------------------------------------------------- anomalies
@router.get("/anomalies", tags=["anomalies"])
def anomalies(days: int | None = Query(None, ge=1, le=1000), metric: str | None = None, scope: str | None = None,
              severity: str | None = None, include_test: bool = False, limit: int = Query(300, ge=1, le=1000),
              _: Principal = Depends(get_principal)):
    last = kpis.data_bounds()["last_complete"]
    rows = db.fetch_all(
        """SELECT * FROM app.anomaly_alerts
           WHERE (%(days)s::int IS NULL OR alert_date > %(last)s::date - %(days)s::int)
             AND (%(metric)s::text IS NULL OR metric = %(metric)s::text)
             AND (%(scope)s::text IS NULL OR scope = %(scope)s::text)
             AND (%(sev)s::text IS NULL OR severity = %(sev)s::text)
             AND (%(test)s OR alert_key NOT LIKE 'TEST|%%')
           ORDER BY alert_date DESC, abs(robust_z) DESC LIMIT %(limit)s""",
        {"days": days, "last": last, "metric": metric, "scope": scope, "sev": severity, "test": include_test, "limit": limit})
    return {"as_of": str(last), "items": _j(rows)}


@router.get("/anomalies/summary", tags=["anomalies"])
def anomalies_summary(_: Principal = Depends(get_principal)):
    base = "FROM app.anomaly_alerts WHERE alert_key NOT LIKE 'TEST|%%'"
    by_type = db.fetch_all(f"SELECT metric, direction, count(*) AS n {base} GROUP BY 1, 2 ORDER BY 3 DESC")
    by_sev = db.fetch_all(f"SELECT severity, count(*) AS n {base} GROUP BY 1")
    timeline = db.fetch_all(f"""SELECT date_trunc('month', alert_date)::date AS month, count(*) AS n,
                                       count(*) FILTER (WHERE severity IN ('high','critical')) AS high {base} GROUP BY 1 ORDER BY 1""")
    reg = db.fetch_one("SELECT metrics FROM app.model_registry WHERE model_name = 'anomaly_detector' AND is_active")
    return {"by_type": _j(by_type), "by_severity": {r["severity"]: r["n"] for r in by_sev}, "timeline": _j(timeline),
            "detector_benchmark": reg["metrics"] if reg else None}


@router.post("/anomalies/run", tags=["anomalies"])
def anomalies_run(body: AnomalyRunIn, _: Principal = Depends(require_admin)):
    res = anomaly_service.run_daily(body.date, body.test_scenario, body.reset_test)
    res["alerts"] = _j(res["alerts"])
    return res


@router.patch("/anomalies/{alert_key:path}", tags=["anomalies"])
def anomalies_patch(alert_key: str, body: AnomalyPatchIn, _: Principal = Depends(require_admin)):
    sets, params = [], []
    if body.explanation is not None:
        sets.append("explanation = %s"); params.append(body.explanation)
    if body.notified:
        sets.append("notified_at = coalesce(notified_at, now())")
    if body.status:
        sets.append("status = %s"); params.append(body.status)
    if not sets:
        raise HTTPException(400, "Nothing to update")
    n = db.execute(f"UPDATE app.anomaly_alerts SET {', '.join(sets)} WHERE alert_key = %s", (*params, alert_key))
    if not n:
        raise HTTPException(404, "Alert not found")
    return {"updated": n, "alert_key": alert_key}


@router.post("/anomalies/{alert_id}/explain", tags=["anomalies"])
def anomalies_explain(alert_id: int, force: bool = False, p: Principal = Depends(get_principal)):
    if force and not p.is_admin:
        raise HTTPException(403, "Only admins can regenerate an explanation")
    a = db.fetch_one("SELECT * FROM app.anomaly_alerts WHERE alert_id = %s", (alert_id,))
    if not a:
        raise HTTPException(404, "Alert not found")
    if a["explanation"] and not force:
        return {"alert_id": alert_id, "explanation": a["explanation"], "cached": True}
    text = anomaly_service.explain(a)
    db.execute("UPDATE app.anomaly_alerts SET explanation = %s WHERE alert_id = %s", (text, alert_id))
    return {"alert_id": alert_id, "explanation": text, "cached": False}


# --------------------------------------------------------------- reports
@router.get("/reports/weekly-kpis", tags=["reports"])
def weekly_kpis(reference_date: dt.date | None = None, _: Principal = Depends(get_principal)):
    return kpis.weekly_digest(reference_date)


@router.post("/reports", tags=["reports"])
def save_report(body: ReportIn, _: Principal = Depends(require_admin)):
    r = db.fetch_one(
        """INSERT INTO app.reports (report_type, period_start, period_end, payload, summary, chart_urls)
           VALUES (%s,%s,%s,%s,%s,%s)
           ON CONFLICT (report_type, period_start, period_end) DO UPDATE
             SET payload = EXCLUDED.payload, summary = EXCLUDED.summary, chart_urls = EXCLUDED.chart_urls, created_at = now()
           RETURNING report_id""",
        (body.report_type, body.period_start, body.period_end, Jsonb(body.payload), body.summary,
         Jsonb(body.chart_urls) if body.chart_urls else None))
    return {"report_id": r["report_id"]}


@router.patch("/reports/{report_id}/delivery", tags=["reports"])
def report_delivery(report_id: int, body: DeliveryIn, _: Principal = Depends(require_admin)):
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    upd["updated_at"] = dt.datetime.now(dt.UTC).isoformat()
    n = db.execute("UPDATE app.reports SET delivery = delivery || %s WHERE report_id = %s", (Jsonb(upd), report_id))
    if not n:
        raise HTTPException(404, "Report not found")
    return {"report_id": report_id, "delivery": upd}


@router.get("/reports", tags=["reports"])
def list_reports(limit: int = Query(20, ge=1, le=100), _: Principal = Depends(get_principal)):
    rows = db.fetch_all("""SELECT report_id, created_at, report_type, period_start, period_end, summary, chart_urls, delivery
                           FROM app.reports ORDER BY period_end DESC, created_at DESC LIMIT %s""", (limit,))
    return {"items": _j(rows)}


# --------------------------------------------------------------- automation center
# Catalogue of the 20 n8n workflows (Automation Center). `dependencies` = workflows this one calls (Execute Workflow nodes) or needs;
# every workflow also depends on WF-19 as its error workflow (shown once on the map, not repeated here).
WORKFLOWS = [
    {"id": "WF-01", "name": "WF-01 InsightFlow Analyst Agent", "n8n_workflow": "WF-01 InsightFlow Analyst Agent", "category": "Analytics", "trigger": "Webhook POST /insightflow-chat",
     "schedule": None, "dependencies": [], "webhook_path": "insightflow-chat", "error_workflow": "WF-19"},
    {"id": "WF-02", "name": "WF-02 Slack Analyst Bot", "n8n_workflow": "WF-02 Slack Analyst Bot", "category": "Analytics", "trigger": "Slack app_mention",
     "schedule": None, "dependencies": ["WF-01"], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-03", "name": "WF-03 Weekly KPI Digest", "n8n_workflow": "WF-03 Weekly KPI Digest", "category": "Reporting", "trigger": "Schedule + manual",
     "schedule": "Mondays 09:00 Africa/Cairo", "dependencies": [], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-04", "name": "WF-04 Daily Anomaly Alerts", "n8n_workflow": "WF-04 Daily Anomaly Alerts", "category": "Monitoring", "trigger": "Schedule + manual test",
     "schedule": "Daily 08:00 Africa/Cairo", "dependencies": [], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-05", "name": "WF-05 ML Tools & Model Ops", "n8n_workflow": "WF-05 ML Tools & Model Ops", "category": "MLOps", "trigger": "Webhook POST /insightflow-ml + schedule",
     "schedule": "Sundays 02:00 Africa/Cairo (retraining)", "dependencies": [], "webhook_path": "insightflow-ml", "error_workflow": "WF-19"},
    {"id": "WF-06", "name": "WF-06 Agent Accuracy Test Suite", "n8n_workflow": "WF-06 Agent Accuracy Test Suite", "category": "Quality", "trigger": "Manual",
     "schedule": None, "dependencies": ["WF-01"], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-07", "name": "WF-07 Smart Data Pipeline", "n8n_workflow": "WF-07 Smart Data Pipeline", "category": "Data", "trigger": "Webhook POST /insightflow-ingest + schedule",
     "schedule": "Every 6 hours Africa/Cairo (stale batch reminder)", "dependencies": [], "webhook_path": "insightflow-ingest", "error_workflow": "WF-19"},
    {"id": "WF-08", "name": "WF-08 Multi-Agent Decision Engine", "n8n_workflow": "WF-08 Multi-Agent Decision Engine", "category": "Analytics", "trigger": "Webhook POST /insightflow-decision",
     "schedule": None, "dependencies": [], "webhook_path": "insightflow-decision", "error_workflow": "WF-19"},
    {"id": "WF-09", "name": "WF-09 Revenue Leakage Detection", "n8n_workflow": "WF-09 Revenue Leakage Detection", "category": "Decision", "trigger": "Schedule + manual",
     "schedule": "Daily 07:30 Africa/Cairo", "dependencies": ["WF-17", "WF-16"], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-10", "name": "WF-10 Customer Churn Prevention", "n8n_workflow": "WF-10 Customer Churn Prevention", "category": "Decision", "trigger": "Schedule + manual",
     "schedule": "Mondays 08:00 Africa/Cairo", "dependencies": ["WF-16"], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-11", "name": "WF-11 Demand Forecasting", "n8n_workflow": "WF-11 Demand Forecasting", "category": "Forecasting", "trigger": "Schedule + manual",
     "schedule": "Daily 06:00 Africa/Cairo", "dependencies": [], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-12", "name": "WF-12 What-If Business Simulator", "n8n_workflow": "WF-12 What-If Business Simulator", "category": "Decision", "trigger": "Webhook POST /insightflow-whatif + manual",
     "schedule": None, "dependencies": [], "webhook_path": "insightflow-whatif", "error_workflow": "WF-19"},
    {"id": "WF-13", "name": "WF-13 Dynamic Pricing Advisor", "n8n_workflow": "WF-13 Dynamic Pricing Advisor", "category": "Decision", "trigger": "Schedule + manual",
     "schedule": "Tuesdays 08:00 Africa/Cairo", "dependencies": ["WF-16"], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-14", "name": "WF-14 Business Risk Radar", "n8n_workflow": "WF-14 Business Risk Radar", "category": "Monitoring", "trigger": "Schedule + manual",
     "schedule": "Every 6 hours Africa/Cairo", "dependencies": [], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-15", "name": "WF-15 Automated Root Cause Investigation", "n8n_workflow": "WF-15 Automated Root Cause Investigation", "category": "Decision", "trigger": "Sub-workflow + webhook POST /insightflow-rootcause + schedule",
     "schedule": "Daily 08:15 Africa/Cairo (anomaly follow-up)", "dependencies": [], "webhook_path": "insightflow-rootcause", "error_workflow": "WF-19"},
    {"id": "WF-16", "name": "WF-16 Decision Approval Engine", "n8n_workflow": "WF-16 Decision Approval Engine", "category": "Decision", "trigger": "Sub-workflow + webhook POST /insightflow-approval (Wait resumes on a decision)",
     "schedule": None, "dependencies": [], "webhook_path": "insightflow-approval", "error_workflow": "WF-19"},
    {"id": "WF-17", "name": "WF-17 Recovery Strategy Optimizer", "n8n_workflow": "WF-17 Recovery Strategy Optimizer", "category": "Decision", "trigger": "Sub-workflow + webhook POST /insightflow-strategies",
     "schedule": None, "dependencies": [], "webhook_path": "insightflow-strategies", "error_workflow": "WF-19"},
    {"id": "WF-18", "name": "WF-18 Closed-Loop Automation", "n8n_workflow": "WF-18 Closed-Loop Automation", "category": "Decision", "trigger": "Schedule + webhook POST /insightflow-closedloop + manual replay",
     "schedule": "Wednesdays 09:00 Africa/Cairo", "dependencies": ["WF-15", "WF-17", "WF-16"], "webhook_path": "insightflow-closedloop", "error_workflow": "WF-19"},
    {"id": "WF-19", "name": "WF-19 Self-Healing Data & ML Pipeline", "n8n_workflow": "WF-19 Self-Healing Data & ML Pipeline", "category": "Reliability", "trigger": "Error Trigger (error workflow of all 20 workflows)",
     "schedule": None, "dependencies": [], "webhook_path": None, "error_workflow": "WF-19"},
    {"id": "WF-20", "name": "WF-20 Executive Intelligence Agent", "n8n_workflow": "WF-20 Executive Intelligence Agent", "category": "Reporting", "trigger": "Schedule + webhook POST /insightflow-executive + manual",
     "schedule": "Weekdays 07:30 Africa/Cairo", "dependencies": [], "webhook_path": "insightflow-executive", "error_workflow": "WF-19"},
]


@cache.ttl_cache(60)
def _n8n_api() -> dict | None:
    s = get_settings()
    if not (s.n8n_api_url and s.n8n_api_key):
        return None
    base, hdr = s.n8n_api_url.rstrip("/") + "/api/v1", {"X-N8N-API-KEY": s.n8n_api_key}
    try:
        wf = httpx.get(f"{base}/workflows", headers=hdr, params={"limit": 100}, timeout=10)
        ex = httpx.get(f"{base}/executions", headers=hdr, params={"limit": 100, "includeData": "false"}, timeout=10)
        wf.raise_for_status(); ex.raise_for_status()
    except httpx.HTTPError as exc:
        return {"error": f"n8n API unavailable: {type(exc).__name__}"}
    wfs = {w["id"]: w for w in wf.json().get("data", [])}
    execs = ex.json().get("data", [])
    return {"workflows": [{"id": w["id"], "name": w["name"], "active": w.get("active"), "updated_at": w.get("updatedAt")}
                          for w in wfs.values() if "InsightFlow" in w["name"] or w["name"].startswith("WF-")],
            "executions": [{"id": e["id"], "workflow": wfs.get(e.get("workflowId"), {}).get("name", e.get("workflowId")),
                            "status": e.get("status") or ("success" if e.get("finished") else "error"),
                            "mode": e.get("mode"), "started_at": e.get("startedAt"), "stopped_at": e.get("stoppedAt")}
                           for e in execs]}


@router.get("/automation/overview", tags=["automation"])
def automation_overview(p: Principal = Depends(get_principal)):
    stats = db.fetch_all("""SELECT workflow, count(*) AS runs, count(*) FILTER (WHERE status = 'success') AS ok,
                                   count(*) FILTER (WHERE status = 'error') AS errors, max(created_at) AS last_run,
                                   avg(duration_ms)::int AS avg_ms
                            FROM app.automation_runs GROUP BY 1""")
    recent = db.fetch_all("SELECT * FROM app.automation_runs ORDER BY created_at DESC LIMIT 50")
    by_day = db.fetch_all("""SELECT created_at::date AS day, count(*) FILTER (WHERE status='success') AS success,
                                    count(*) FILTER (WHERE status='error') AS error
                             FROM app.automation_runs WHERE created_at > now() - interval '30 days' GROUP BY 1 ORDER BY 1""")
    chats = db.fetch_all("""SELECT channel, engine, count(*) AS n, max(created_at) AS last FROM app.query_history
                            GROUP BY 1, 2 ORDER BY 3 DESC""")
    smap = {r["workflow"]: r for r in stats}
    catalogue = []
    for w in WORKFLOWS:
        st = smap.get(w["id"]) or {}
        runs = st.get("runs", 0)
        catalogue.append({**w, "runs": runs, "success": st.get("ok", 0), "errors": st.get("errors", 0),
                          "success_rate": round(st.get("ok", 0) / runs * 100, 1) if runs else None,
                          "last_run": to_jsonable(st.get("last_run")), "avg_ms": st.get("avg_ms")})
    total = sum(c["runs"] for c in catalogue)
    ok = sum(c["success"] for c in catalogue)
    recent = _j(recent)
    if not p.is_admin:                 # run details are operational data: admins only
        for r in recent:
            r.pop("details", None)
    return {"workflows": catalogue, "recent_runs": recent, "runs_by_day": _j(by_day), "channels": _j(chats),
            "totals": {"runs": total, "success": ok, "errors": total - ok,
                       "success_rate": round(ok / total * 100, 1) if total else None},
            "n8n_api": _n8n_api(), "agent_engine": __import__("app.agent.engine", fromlist=["engine_name"]).engine_name()}


@router.post("/automation/runs", tags=["automation"])
def automation_run(body: AutomationRunIn, _: Principal = Depends(require_admin)):
    r = db.fetch_one("""INSERT INTO app.automation_runs (workflow, status, trigger, duration_ms, details)
                        VALUES (%s,%s,%s,%s,%s) RETURNING run_id""",
                     (body.workflow, body.status, body.trigger, body.duration_ms, Jsonb(body.details or {})))
    return {"run_id": r["run_id"]}


# --------------------------------------------------------------- evaluation (20 business questions)
def _cases() -> list[dict]:
    return json.loads(EVAL_FILE.read_text(encoding="utf-8"))["cases"]


@router.get("/eval/cases", tags=["eval"])
def eval_cases(_: Principal = Depends(require_admin)):
    return {"cases": [{k: c[k] for k in ("id", "category", "question", "session", "follow_up_of") if k in c} for c in _cases()]}


@router.post("/eval/score", tags=["eval"])
def eval_score(body: EvalScoreIn, _: Principal = Depends(require_admin)):
    from app.services.evaluation import score_case
    case = next((c for c in _cases() if c["id"] == body.case_id), None)
    if not case:
        raise HTTPException(404, "Unknown case")
    res = score_case(case, body.request_id)
    db.execute("""INSERT INTO app.eval_results (run_id, case_id, category, question, passed, expected, actual, sql_text, engine, notes)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
               (body.run_id, case["id"], case["category"], case["question"], res["passed"], Jsonb(res["expected"]),
                Jsonb(res["actual"]), res.get("sql"), body.engine, res.get("notes")))
    return {"run_id": body.run_id, "case_id": case["id"], "category": case["category"], **res}


@router.get("/eval/runs", tags=["eval"])
def eval_runs(_: Principal = Depends(require_admin)):
    rows = db.fetch_all("""SELECT run_id, engine, min(created_at) AS started, count(*) AS cases,
                                  count(*) FILTER (WHERE passed) AS passed FROM app.eval_results
                           GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20""")
    return {"runs": _j(rows)}
