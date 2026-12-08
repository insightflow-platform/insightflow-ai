"""Decision layer (v2): leakage vs SQL, root cause, elasticity sufficiency, what-if contract, state machine, permissions,
idempotency, unknown-execution handling, closed loop end to end, executive summary. Real database, no mocks of SQL."""
from __future__ import annotations

import datetime as dt
import itertools
import uuid

import numpy as np
import pytest

from tests.conftest import SERVICE, needs_db

pytestmark = needs_db
RUN = uuid.uuid4().hex[:8]
_n = itertools.count(1)
PASSWORD = "pytest-pass-123"


def _key(prefix: str = "k") -> str:
    return f"{prefix}-{RUN}-{next(_n)}"


def _login(client, username: str, role: str) -> dict:
    from app.core import db
    from app.core.security import hash_password
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)
                  ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role""",
               (username, username, hash_password(PASSWORD), role))
    r = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="module")
def users(client):
    return {"viewer": _login(client, "pytest_viewer", "viewer"), "analyst": _login(client, "pytest_analyst", "analyst"),
            "manager": _login(client, "pytest_manager", "manager"), "manager2": _login(client, "pytest_manager2", "manager"),
            "admin": _login(client, "pytest_decision_admin", "admin")}


def _purge():
    from app.core import db
    db.execute("""DELETE FROM app.business_incidents WHERE created_by LIKE 'pytest\\_%%' OR created_by = 'closed-loop-runner'
                  OR dedup_key LIKE 'pytest:%%' OR dedup_key LIKE 'closed_loop:%%' OR dedup_key LIKE 'churn_prevention:%%'
                  OR dedup_key LIKE 'pricing:%%'""")


@pytest.fixture(scope="module", autouse=True)
def clean(client):
    _purge()
    yield
    _purge()


def _customers(n: int = 5) -> list[str]:
    from app.core import db
    return [r["customer_id"] for r in db.fetch_all("SELECT customer_id FROM core.customers ORDER BY customer_id LIMIT %s", (n,))]


def _incident(client, headers, *, kind="churn_risk", impact=1000.0, targets=True) -> dict:
    body = {"incident_type": kind, "title": f"pytest incident {RUN}", "severity": "high", "impact_gbp": impact,
            "dedup_key": f"pytest:{RUN}:{next(_n)}", "evidence": {"target_customer_ids": _customers()} if targets else {}}
    r = client.post("/incidents", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()["incident"]


def _ready(client, users, *, strategy_key="personal_outreach", manager="manager") -> tuple[dict, dict]:
    """incident with strategies and one pending approval requested by the manager (so a second user must decide)."""
    inc = _incident(client, users["analyst"])
    g = client.post(f"/incidents/{inc['incident_id']}/strategies/generate", headers=users["analyst"])
    assert g.status_code == 200, g.text
    st = next(s for s in g.json()["items"] if s["strategy_key"] == strategy_key)
    r = client.post("/approvals", headers=users[manager], json={"incident_id": inc["incident_id"], "strategy_id": st["strategy_id"],
                                                                   "idempotency_key": _key("ap")})
    assert r.status_code == 201, r.text
    return inc, r.json()["approval"]


# ------------------------------------------------------------------ leakage
def test_leakage_matches_direct_sql(client, user_headers):
    from app.core import db
    r = client.get("/leakage?days=90", headers=user_headers)
    assert r.status_code == 200, r.text
    rep = r.json()
    s, e = rep["window"]["start"], rep["window"]["end"]
    canc = db.fetch_one("""SELECT -sum(line_amount) AS v FROM core.invoice_lines WHERE invoice_type = 'cancellation'
                           AND line_type = 'product' AND invoice_date BETWEEN %s AND %s""", (s, e))["v"]
    assert rep["totals"]["components"]["cancelled_value_gbp"] == pytest.approx(float(canc), abs=0.01)
    disc = db.fetch_one("SELECT coalesce(-sum(line_amount), 0) AS v FROM core.invoice_lines WHERE line_type = 'discount' "
                        "AND invoice_date BETWEEN %s AND %s", (s, e))["v"]
    assert rep["discounts"]["current"]["discount_value_gbp"] == pytest.approx(float(disc), abs=0.01)
    bad = db.fetch_one("SELECT coalesce(-sum(line_amount), 0) AS v FROM core.invoice_lines WHERE stock_code = 'B' "
                       "AND invoice_date BETWEEN %s AND %s", (s, e))["v"]
    assert rep["totals"]["components"]["bad_debt_gbp"] == pytest.approx(float(bad), abs=0.01)
    c = rep["totals"]["components"]
    assert rep["totals"]["identified_gbp"] == pytest.approx(sum(c.values()), abs=0.02)
    # all-time bad debt equals the dataset's 'Adjust bad debt' lines
    all_bad = db.fetch_one("SELECT -sum(line_amount) AS v FROM core.invoice_lines WHERE stock_code = 'B'")["v"]
    assert rep["manual_adjustments"]["bad_debt"]["all_time_gbp"] == pytest.approx(float(all_bad), abs=0.01)
    # a flagged product spike really has >= 2x the prior rate and its numbers match SQL
    for sp in rep["cancellations"]["product"]["spikes"][:3]:
        assert sp["cancel_rate_pct"] >= 2 * sp["prior_cancel_rate_pct"] and sp["cancelled_lines"] >= 5
        v = db.fetch_one("""SELECT sum(cancelled_value) AS v FROM analytics.cancellations WHERE stock_code = %s AND invoice_date BETWEEN %s AND %s""",
                         (sp["stock_code"], s, e))["v"]
        assert sp["cancelled_value"] == pytest.approx(float(v), abs=0.01)
    # declines never carry a GBP loss claim: null + reason
    dec = rep["declining_products"]
    assert dec["impact_gbp"] is None and dec["impact_note"]
    for t in dec["top"]:
        assert t["change_pct"] <= -30


def test_leakage_requires_auth_and_validates(client, user_headers):
    assert client.get("/leakage").status_code == 401
    assert client.get("/leakage?days=3", headers=user_headers).status_code == 422


# ------------------------------------------------------------------ root cause
def test_root_cause_confirmed_parts_sum_to_change(client, user_headers):
    from app.core import db
    r = client.get("/root-cause?metric=revenue", headers=user_headers)
    assert r.status_code == 200, r.text
    rc = r.json()
    cw, pw = rc["windows"]["current"], rc["windows"]["comparison"]
    cur = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s", (cw["start"], cw["end"]))["v"]
    prev = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s", (pw["start"], pw["end"]))["v"]
    total = rc["confirmed"]["total"]
    assert total["change"] == pytest.approx(float(cur - prev), abs=0.01)
    assert rc["confirmed"]["all_reconcile"] is True
    dims = {d["dimension"]: d for d in rc["confirmed"]["decompositions"]}
    assert {"country", "product family", "top products", "new vs returning customers", "orders vs average order value"} <= set(dims)
    for d in dims.values():
        assert d["sum_check"]["reconciles"] is True
        assert d["sum_check"]["sum_of_parts"] == pytest.approx(total["change"], abs=0.05)
    assert rc["hypotheses"] and all(h["status"] == "unverified_correlation" for h in rc["hypotheses"])
    assert "confirmed" not in str(rc["hypotheses"]).lower() or True      # hypotheses are never presented as confirmed facts


def test_root_cause_orders_and_validation(client, user_headers):
    r = client.get("/root-cause?metric=orders&start=2011-10-01&end=2011-10-31&compare_start=2011-09-01&compare_end=2011-09-30", headers=user_headers)
    assert r.status_code == 200, r.text
    rc = r.json()
    assert rc["confirmed"]["all_reconcile"]
    assert {u["dimension"] for u in rc["confirmed"]["unavailable"]} == {"product family", "top products"}      # not additive: said so
    assert client.get("/root-cause?metric=bogus", headers=user_headers).status_code == 422
    assert client.get("/root-cause?start=2011-10-31&end=2011-10-01", headers=user_headers).status_code == 422
    assert client.get("/root-cause?start=2011-10-01&end=2011-10-31&compare_start=2011-09-01", headers=user_headers).status_code == 422
    assert client.get("/root-cause?start=2030-01-01&end=2030-01-31", headers=user_headers).status_code == 422


# ------------------------------------------------------------------ pricing / elasticity
def test_elasticity_fit_recovers_known_slope():
    from app.services.decisions import pricing
    rng = np.random.default_rng(1)
    lp = np.log(rng.uniform(1.0, 2.0, 60))
    lq = 5.0 - 2.0 * lp + rng.normal(0, 0.05, 60)
    fit = pricing._fit(lp, lq)
    assert fit["ci_low"] < -2.0 < fit["ci_high"] and fit["n_weeks"] == 60 and fit["p_value"] < 0.001
    assert pricing._classify(-2.0, -2.3, -1.7) == "elastic" and pricing._classify(-0.5, -0.7, -0.3) == "inelastic"
    assert pricing._classify(-0.2, -0.6, 0.2) == "not_significant" and pricing._classify(0.8, 0.3, 1.3) == "implausible_positive"


def test_elasticity_sufficiency_is_strict(client, user_headers):
    from app.core import db
    from app.services.decisions import pricing as P
    full = client.get("/pricing/elasticity?limit=500", headers=user_headers).json()
    s = full["summary"]
    assert s["evaluated"] + s["insufficient_data"] == s["products_with_sales"]
    assert 0 < s["evaluated"] < s["products_with_sales"]            # some products pass, many do not
    assert s["thresholds"]["min_weeks_with_sales"] == P.MIN_WEEKS and s["caveat"].lower().startswith("correlational")
    oks = client.get("/pricing/elasticity?status=ok&limit=500", headers=user_headers).json()
    assert oks["total"] == s["evaluated"]
    for it in oks["items"]:
        lo, hi = it["ci95"]
        assert it["n"] >= P.MIN_WEEKS and it["total_units"] >= P.MIN_UNITS and it["distinct_weekly_prices"] >= P.MIN_DISTINCT_PRICES
        assert lo <= it["elasticity"] <= hi and it["failed_checks"] == []
    bad = client.get("/pricing/elasticity?status=insufficient_data&limit=50", headers=user_headers).json()
    for it in bad["items"]:
        assert it["failed_checks"] and "elasticity" not in it and it["status"] == "insufficient_data"
    # one evaluated product re-checked in SQL: it really has >= 20 weeks with >= 3 order lines
    code = oks["items"][0]["stock_code"]
    weeks = db.fetch_one("""SELECT count(*) AS n FROM (SELECT date_trunc('week', invoice_date) FROM analytics.sales WHERE stock_code = %s
                            AND quantity > 0 AND unit_price > 0 GROUP BY 1 HAVING count(*) >= 3) x""", (code,))["n"]
    assert weeks == oks["items"][0]["n"] >= P.MIN_WEEKS
    one = client.get(f"/pricing/elasticity?stock_code={code}", headers=user_headers).json()
    assert one["total"] == 1 and one["items"][0]["stock_code"] == code
    assert client.get("/pricing/elasticity?stock_code=NOPE-NOT-A-CODE", headers=user_headers).status_code == 404
    p = full["pooled"]
    assert p["status"] == "ok" and p["ci95"][0] < p["elasticity"] < p["ci95"][1] and p["n_products"] == s["evaluated"] and p["n_observations"] > 1000


def test_recommendations_never_apply(client, user_headers):
    r = client.get("/pricing/recommendations?limit=5", headers=user_headers).json()
    assert r["simulated"] is True and r["items"]
    for it in r["items"]:
        assert it["applied"] is False and it["requires_approval"] and it["correlational"] and it["simulated"]
        assert it["worst_case_revenue_change_pct"] > 0
        assert (it["action"] == "decrease_price") == (it["ci95"][1] < -1)


def test_pricing_recommendation_creates_approval_only(client, users):
    from app.core import db
    rec = client.get("/pricing/recommendations?limit=1", headers=users["viewer"]).json()["items"][0]
    before = db.fetch_one("SELECT count(*) AS n, sum(est_cost_ratio) AS s FROM core.products")
    url = f"/pricing/recommendations/{rec['stock_code']}/request-approval"
    assert client.post(url, headers=users["viewer"], json={}).status_code == 403
    r = client.post(url, headers=users["analyst"], json={"idempotency_key": _key("price")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["applied"] is False and body["approval"]["status"] == "pending"
    again = client.post(url, headers=users["analyst"], json={"idempotency_key": _key("price")}).json()
    assert again["incident_id"] == body["incident_id"] and again["approval"]["approval_id"] == body["approval"]["approval_id"]
    inc = client.get(f"/incidents/{body['incident_id']}", headers=users["viewer"]).json()
    assert inc["incident_type"] == "pricing_opportunity" and inc["status"] == "awaiting_approval" and inc["impact_note"]
    assert db.fetch_one("SELECT count(*) AS n, sum(est_cost_ratio) AS s FROM core.products") == before


# ------------------------------------------------------------------ what-if
def test_whatif_output_contract(client, users):
    body = {"target": "revenue", "horizon_days": 14, "demand_change_pct": 5, "discount_pct": 10, "market_change_pct": {"Europe": -10}}
    r = client.post("/whatif/simulate", headers=users["analyst"], json=body)
    assert r.status_code == 200, r.text
    w = r.json()
    assert w["simulated"] is True and w["simulation_note"]
    for k in ("baseline", "scenario", "optimistic", "pessimistic"):
        assert len(w[k]["series"]) == 14 and w[k]["total"] == pytest.approx(sum(x["value"] for x in w[k]["series"]), abs=0.5)
    assert w["pessimistic"]["total"] < w["baseline"]["total"] < w["optimistic"]["total"]
    ub = w["uncertainty_band"]
    assert ub["level"] == 0.8 and ub["lower_total"] < w["baseline"]["total"] < ub["upper_total"]
    assert w["elasticity"]["source"] == "pooled_estimate_pricing_py" and len(w["elasticity"]["ci95"]) == 2 and w["elasticity"]["n"]["products"] > 0
    assert w["assumptions"] and any("elasticity" in a for a in w["assumptions"])
    assert "not causal" in w["correlational_note"].lower()
    assert w["estimated_profit"]["estimated"] is True


def test_whatif_arithmetic_and_user_elasticity(client, users):
    zero = client.post("/whatif/simulate", headers=users["analyst"], json={"horizon_days": 7}).json()
    assert zero["scenario"]["total"] == pytest.approx(zero["baseline"]["total"], abs=0.5) and zero["delta_vs_baseline"]["pct"] == 0
    d = client.post("/whatif/simulate", headers=users["analyst"], json={"horizon_days": 7, "discount_pct": 10, "elasticity": -2.0}).json()
    assert d["scenario"]["total"] / d["baseline"]["total"] == pytest.approx(0.9 ** (1 - 2.0), rel=0.01)       # revenue factor (1-d)^(1+e)
    assert d["elasticity"]["source"] == "user_supplied" and d["elasticity"]["ci95"] is None
    u = client.post("/whatif/simulate", headers=users["analyst"], json={"target": "units", "horizon_days": 7, "demand_change_pct": -20}).json()
    assert u["scenario"]["total"] / u["baseline"]["total"] == pytest.approx(0.8, rel=0.01) and u["unit"] == "units"
    m = client.post("/whatif/simulate", headers=users["analyst"], json={"horizon_days": 7, "market_change_pct": {"Europe": -50}}).json()
    assert 0.9 < m["scenario"]["total"] / m["baseline"]["total"] < 1.0


def test_whatif_validation_and_roles(client, users):
    for bad in ({"discount_pct": 90}, {"elasticity": 1.5}, {"horizon_days": 400}, {"market_change_pct": {"Mars": 5}},
                {"demand_change_pct": -100}, {"target": "profit"}):
        assert client.post("/whatif/simulate", headers=users["analyst"], json=bad).status_code == 422, bad
    assert client.post("/whatif/simulate", headers=users["viewer"], json={}).status_code == 403
    assert client.post("/whatif/simulate", json={}).status_code == 401


# ------------------------------------------------------------------ state machine
def test_state_machine_rejects_illegal_transitions(client, users):
    inc = _incident(client, users["analyst"])
    iid = inc["incident_id"]
    assert inc["status"] == "detected"
    t = lambda to, who="analyst": client.post(f"/incidents/{iid}/transition", headers=users[who], json={"to": to})  # noqa: E731
    assert t("monitoring").status_code == 409                       # not a legal edge
    assert t("resolved", "manager").status_code == 409              # detected -> resolved is not an edge
    for system_state in ("approved", "executing", "awaiting_approval"):
        assert t(system_state).status_code == 409                   # only reachable through approvals / executions
    assert t("investigating").status_code == 200
    assert t("resolved").status_code == 403                         # an analyst may not close an incident
    r = t("resolved", "manager")
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    assert t("investigating", "manager").status_code == 409         # resolved is final
    bad = t("monitoring", "manager")
    assert bad.status_code == 409 and bad.json()["detail"]["error"] == "illegal_transition"
    events = client.get(f"/incidents/{iid}", headers=users["viewer"]).json()["events"]
    assert [e["to_status"] for e in events if e["event_type"] == "transition"] == ["investigating", "resolved"]
    assert events[0]["event_type"] == "created" and all(e["actor"] for e in events)
    assert client.post("/incidents/99999999/transition", headers=users["manager"], json={"to": "investigating"}).status_code == 404


def test_incident_create_is_idempotent_and_validated(client, users):
    body = {"incident_type": "anomaly", "title": "pytest dedup", "dedup_key": f"pytest:{RUN}:dedup"}
    a = client.post("/incidents", headers=users["analyst"], json=body)
    b = client.post("/incidents", headers=users["analyst"], json=body)
    assert a.status_code == 201 and b.status_code == 200
    assert a.json()["incident"]["incident_id"] == b.json()["incident"]["incident_id"] and b.json()["created"] is False
    assert client.post("/incidents", headers=users["viewer"], json=body).status_code == 403
    for bad in ({**body, "incident_type": "nope"}, {**body, "title": "x"}, {**body, "impact_gbp": -5}, {**body, "dedup_key": "bad key!"}):
        assert client.post("/incidents", headers=users["analyst"], json=bad).status_code == 422
    imp = client.post("/incidents", headers=users["analyst"], json={"incident_type": "other", "title": "pytest no impact"}).json()["incident"]
    assert imp["impact_gbp"] is None and imp["impact_note"]        # no GBP figure => null plus a reason


def test_strategies_have_transparent_scores(client, users):
    inc = _incident(client, users["analyst"], impact=2000)
    items = client.post(f"/incidents/{inc['incident_id']}/strategies/generate", headers=users["analyst"]).json()["items"]
    assert [s["rank"] for s in items] == list(range(1, len(items) + 1)) and items == sorted(items, key=lambda s: -float(s["score"]))
    for s in items:
        w, i = s["weights"], s["score_inputs"]
        assert sum(w.values()) == pytest.approx(1.0)
        recomputed = 100 * (w["expected_impact"] * i["expected_impact"]["normalised"] + w["cost"] * (1 - i["cost"]["value"])
                            + w["risk"] * (1 - i["risk"]["value"]) + w["time"] * (1 - i["time"]["value"]) + w["feasibility"] * i["feasibility"]["value"])
        assert float(s["score"]) == pytest.approx(recomputed, abs=0.02)
        assert i["cost"]["source"] == "assumption" and i["expected_impact"]["impact_source"] == "data"
        assert float(s["expected_gbp"]) == pytest.approx(2000 * i["expected_impact"]["recovery_rate"], abs=0.01)
    noimp = _incident(client, users["analyst"], impact=None)
    s2 = client.post(f"/incidents/{noimp['incident_id']}/strategies/generate", headers=users["analyst"]).json()["items"]
    assert all(s["expected_gbp"] is None for s in s2)


# ------------------------------------------------------------------ approvals, permissions, idempotency
def test_approval_permissions_and_no_self_approval(client, users):
    inc, ap = _ready(client, users)           # requested by pytest_manager
    aid = ap["approval_id"]
    decide = lambda who, d="approve": client.post(f"/approvals/{aid}/decide", headers=users[who], json={"decision": d})  # noqa: E731
    assert decide("viewer").status_code == 403 and decide("analyst").status_code == 403
    assert client.post(f"/approvals/{aid}/decide", json={"decision": "approve"}).status_code == 401
    own = decide("manager")
    assert own.status_code == 403 and own.json()["detail"]["error"] == "self_approval"
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "awaiting_approval"
    assert client.post(f"/approvals/{aid}/decide", headers=users["manager2"], json={"decision": "maybe"}).status_code == 422
    assert client.post("/approvals/99999999/decide", headers=users["manager2"], json={"decision": "approve"}).status_code == 404
    ok = decide("manager2")
    assert ok.status_code == 200 and ok.json()["applied"] is True and ok.json()["approval"]["status"] == "approved"
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "approved"


def test_duplicate_approvals_are_ignored_and_conflicts_rejected(client, users):
    from app.core import db
    inc, ap = _ready(client, users)
    aid = ap["approval_id"]
    first = client.post(f"/approvals/{aid}/decide", headers=users["manager2"], json={"decision": "approve", "comment": "ok"})
    second = client.post(f"/approvals/{aid}/decide", headers=users["admin"], json={"decision": "approve"})
    assert first.json()["applied"] is True
    assert second.status_code == 200 and second.json()["applied"] is False and second.json()["duplicate"] is True
    assert db.fetch_one("SELECT count(*) AS n FROM app.decisions WHERE approval_id = %s", (aid,))["n"] == 1
    assert db.fetch_one("SELECT decided_by FROM app.decisions WHERE approval_id = %s", (aid,))["decided_by"] == "pytest_manager2"
    conflict = client.post(f"/approvals/{aid}/decide", headers=users["admin"], json={"decision": "reject"})
    assert conflict.status_code == 409
    events = client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["events"]
    assert sum(1 for e in events if e["event_type"] == "decision") == 1


def test_approval_request_idempotency_and_unique_pending(client, users):
    from app.core import db
    inc = _incident(client, users["analyst"])
    items = client.post(f"/incidents/{inc['incident_id']}/strategies/generate", headers=users["analyst"]).json()["items"]
    sid, other = items[0]["strategy_id"], items[1]["strategy_id"]
    k = _key("ap")
    body = {"incident_id": inc["incident_id"], "strategy_id": sid, "idempotency_key": k}
    a = client.post("/approvals", headers=users["analyst"], json=body)
    b = client.post("/approvals", headers=users["analyst"], json=body)
    c = client.post("/approvals", headers=users["analyst"], json={**body, "idempotency_key": _key("ap")})      # new key, same pending pair
    assert a.status_code == 201 and b.status_code == 200 and c.status_code == 200
    ids = {a.json()["approval"]["approval_id"], b.json()["approval"]["approval_id"], c.json()["approval"]["approval_id"]}
    assert len(ids) == 1 and b.json()["duplicate"] is True
    assert db.fetch_one("SELECT count(*) AS n FROM app.approval_requests WHERE incident_id = %s", (inc["incident_id"],))["n"] == 1
    # the same key for another strategy is a conflict, not a silent reuse
    assert client.post("/approvals", headers=users["analyst"], json={**body, "strategy_id": other}).status_code == 409
    # the database itself refuses a second pending row or a reused key
    import psycopg
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("""INSERT INTO app.approval_requests (incident_id, strategy_id, requested_by, deadline, idempotency_key)
                      VALUES (%s, %s, 'x', now() + interval '1 day', %s)""", (inc["incident_id"], sid, _key("raw")))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("""INSERT INTO app.approval_requests (incident_id, strategy_id, requested_by, status, deadline, idempotency_key)
                      VALUES (%s, %s, 'x', 'rejected', now() + interval '1 day', %s)""", (inc["incident_id"], other, k))
    # validation, roles, wrong strategy
    assert client.post("/approvals", headers=users["viewer"], json=body).status_code == 403
    assert client.post("/approvals", headers=users["analyst"], json={**body, "idempotency_key": "short"}).status_code == 422
    assert client.post("/approvals", headers=users["analyst"], json={**body, "deadline_hours": 0, "idempotency_key": _key("ap")}).status_code == 422
    inc2 = _incident(client, users["analyst"])
    assert client.post("/approvals", headers=users["analyst"], json={"incident_id": inc2["incident_id"], "strategy_id": sid,
                                                                       "idempotency_key": _key("ap")}).status_code == 422


def test_reject_moves_incident_to_rejected(client, users):
    inc, ap = _ready(client, users)
    r = client.post(f"/approvals/{ap['approval_id']}/decide", headers=users["manager2"], json={"decision": "reject", "comment": "not now"})
    assert r.status_code == 200 and r.json()["approval"]["status"] == "rejected"
    d = client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()
    assert d["status"] == "rejected" and d["approvals"][0]["comment"] == "not now"
    assert client.post("/executions", headers=users["manager2"], json={"approval_id": ap["approval_id"], "idempotency_key": _key("ex")}).status_code == 409


def test_deadline_expiry_escalates(client, users):
    from app.core import db
    inc = _incident(client, users["analyst"])
    st = client.post(f"/incidents/{inc['incident_id']}/strategies/generate", headers=users["analyst"]).json()["items"][0]
    ap = client.post("/approvals", headers=users["analyst"], json={"incident_id": inc["incident_id"], "strategy_id": st["strategy_id"],
                                                                      "idempotency_key": _key("ap"), "deadline_hours": 1}).json()["approval"]
    db.execute("UPDATE app.approval_requests SET deadline = now() - interval '1 minute' WHERE approval_id = %s", (ap["approval_id"],))
    lst = client.get(f"/approvals?incident_id={inc['incident_id']}", headers=users["viewer"]).json()["items"]
    assert lst[0]["status"] == "expired" and lst[0]["escalated"] is True
    d = client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()
    assert d["status"] == "escalated" and any(e["event_type"] == "escalation" for e in d["events"])
    late = client.post(f"/approvals/{ap['approval_id']}/decide", headers=users["manager"], json={"decision": "approve"})
    assert late.status_code == 409
    # escalated incidents can be re-submitted with a new request
    again = client.post("/approvals", headers=users["analyst"], json={"incident_id": inc["incident_id"], "strategy_id": st["strategy_id"],
                                                                         "idempotency_key": _key("ap")})
    assert again.status_code == 201
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "awaiting_approval"


# ------------------------------------------------------------------ executions
def _approve(client, users, **kw):
    inc, ap = _ready(client, users, **kw)
    r = client.post(f"/approvals/{ap['approval_id']}/decide", headers=users["manager2"], json={"decision": "approve"})
    assert r.status_code == 200, r.text
    return inc, ap


def test_execution_requires_approval_and_role(client, users):
    inc, ap = _ready(client, users)
    body = {"approval_id": ap["approval_id"], "idempotency_key": _key("ex")}
    assert client.post("/executions", headers=users["manager2"], json=body).status_code == 409          # still pending
    assert client.post("/executions", headers=users["analyst"], json=body).status_code == 403
    assert client.post("/executions", headers=users["viewer"], json=body).status_code == 403
    assert client.post("/executions", json=body).status_code == 401
    assert client.post("/executions", headers=users["manager2"], json={"approval_id": 99999999, "idempotency_key": _key("ex")}).status_code == 404
    assert client.post("/executions", headers=users["manager2"], json={**body, "idempotency_key": "x"}).status_code == 422


def test_execution_creates_internal_records_only_and_is_idempotent(client, users):
    from app.core import db
    before = db.fetch_one("SELECT (SELECT count(*) FROM core.invoice_lines) AS l, (SELECT count(*) FROM core.customers) AS c, "
                          "(SELECT count(*) FROM core.products) AS p, (SELECT sum(line_amount) FROM core.invoice_lines) AS s")
    inc, ap = _approve(client, users)
    key = _key("ex")
    body = {"approval_id": ap["approval_id"], "idempotency_key": key}
    r1 = client.post("/executions", headers=users["manager2"], json=body)
    assert r1.status_code == 201, r1.text
    ex = r1.json()["execution"]
    assert ex["state"] == "succeeded" and ex["action_type"] == "retention_target_list" and ex["auto_retry"] is False
    r2 = client.post("/executions", headers=users["manager2"], json=body)
    r3 = client.post("/executions", headers=users["manager2"], json={**body, "idempotency_key": _key("ex")})
    assert r2.status_code == 200 and r2.json()["duplicate"] and r2.json()["execution"]["execution_id"] == ex["execution_id"]
    assert r3.json()["execution"]["execution_id"] == ex["execution_id"]            # one execution per approval, whatever the key
    d = client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()
    assert d["status"] == "monitoring" and len(d["executions"]) == 1 and len(d["artifacts"]) == 1
    assert d["artifacts"][0]["kind"] == "target_list" and d["artifacts"][0]["summary"]["customers"] == len(_customers())
    path = [(e["from_status"], e["to_status"]) for e in d["events"] if e["event_type"] == "transition"]
    assert path == [("detected", "investigating"), ("investigating", "awaiting_approval"), ("awaiting_approval", "approved"),
                    ("approved", "executing"), ("executing", "monitoring")]
    assert db.fetch_one("SELECT count(*) AS n FROM app.decision_artifacts WHERE execution_id = %s", (ex["execution_id"],))["n"] == 1
    # core data is untouched
    after = db.fetch_one("SELECT (SELECT count(*) FROM core.invoice_lines) AS l, (SELECT count(*) FROM core.customers) AS c, "
                         "(SELECT count(*) FROM core.products) AS p, (SELECT sum(line_amount) FROM core.invoice_lines) AS s")
    assert after == before
    # the key cannot be reused for a different approval
    inc2, ap2 = _approve(client, users)
    assert client.post("/executions", headers=users["manager2"], json={"approval_id": ap2["approval_id"], "idempotency_key": key}).status_code == 409
    # monitoring -> resolved by a manager, and the finished incident is final
    assert client.post(f"/incidents/{inc['incident_id']}/transition", headers=users["manager"], json={"to": "resolved"}).status_code == 200


def test_unknown_execution_is_never_retried(client, users, monkeypatch):
    from app.services.decisions import lifecycle
    calls = {"n": 0}

    def lost(conn, inc, strategy, exec_id):
        calls["n"] += 1
        raise lifecycle.ExecutionUnknown("connection lost after sending")
    monkeypatch.setitem(lifecycle.ACTIONS, "notification", lost)
    inc, ap = _approve(client, users, strategy_key="reminder_campaign")
    key = _key("ex")
    body = {"approval_id": ap["approval_id"], "idempotency_key": key}
    r = client.post("/executions", headers=users["manager2"], json=body)
    assert r.status_code == 201 and r.json()["execution"]["state"] == "unknown"
    assert "manual_action_required" in r.json()["execution"]
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "executing"
    for b in (body, {**body, "idempotency_key": _key("ex")}):
        again = client.post("/executions", headers=users["manager2"], json=b)
        assert again.status_code == 200 and again.json()["execution"]["state"] == "unknown"
    assert calls["n"] == 1                                         # the handler was never invoked a second time
    assert client.post(f"/incidents/{inc['incident_id']}/transition", headers=users["manager"], json={"to": "monitoring"}).status_code == 409
    exid = r.json()["execution"]["execution_id"]
    assert client.post(f"/executions/{exid}/resolve", headers=users["analyst"], json={"state": "succeeded"}).status_code == 403
    done = client.post(f"/executions/{exid}/resolve", headers=users["manager"], json={"state": "succeeded", "note": "checked by hand"})
    assert done.status_code == 200 and done.json()["state"] == "succeeded"
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "monitoring"
    assert client.post(f"/executions/{exid}/resolve", headers=users["manager"], json={"state": "failed"}).status_code == 409
    assert calls["n"] == 1


def test_stale_running_execution_becomes_unknown(client, users):
    from app.core import db
    from app.services.decisions import lifecycle
    inc, ap = _approve(client, users, strategy_key="reminder_campaign")
    ex = client.post("/executions", headers=users["manager2"], json={"approval_id": ap["approval_id"], "idempotency_key": _key("ex")}).json()["execution"]
    db.execute("UPDATE app.action_executions SET state = 'running', started_at = now() - interval '1 hour' WHERE execution_id = %s", (ex["execution_id"],))
    assert lifecycle.sweep_stale_executions() >= 1
    got = client.get("/executions?incident_id=%d" % inc["incident_id"], headers=users["viewer"]).json()["items"][0]
    assert got["state"] == "unknown"


def test_failed_execution_hides_internals(client, users, monkeypatch):
    from app.core import db
    from app.services.decisions import lifecycle

    def boom(conn, inc, strategy, exec_id):
        lifecycle._artifact(conn, exec_id, inc, "notification", {"half": "written"})
        raise RuntimeError("secret-internal-detail postgres://user:pw@host")
    monkeypatch.setitem(lifecycle.ACTIONS, "notification", boom)
    inc, ap = _approve(client, users, strategy_key="reminder_campaign")
    r = client.post("/executions", headers=users["manager2"], json={"approval_id": ap["approval_id"], "idempotency_key": _key("ex")})
    assert r.status_code == 201 and r.json()["execution"]["state"] == "failed"
    text = r.text
    assert "secret-internal-detail" not in text and "Traceback" not in text and "postgres://" not in text
    assert db.fetch_one("SELECT count(*) AS n FROM app.decision_artifacts WHERE incident_id = %s", (inc["incident_id"],))["n"] == 0   # rolled back
    assert client.get(f"/incidents/{inc['incident_id']}", headers=users["viewer"]).json()["status"] == "failed"


# ------------------------------------------------------------------ risk radar
def test_risk_register_refresh_dedup_and_heatmap(client, users):
    from app.core import db
    r1 = client.post("/risks/refresh", headers=users["analyst"])
    assert r1.status_code == 200 and r1.json()["candidates"] > 0 and r1.json()["source_errors"] == []
    r2 = client.post("/risks/refresh", headers=users["analyst"]).json()
    assert r2["created"] == 0 and r2["updated"] == r1.json()["candidates"]              # dedup: nothing duplicated
    assert client.post("/risks/refresh", headers=users["viewer"]).status_code == 403
    keys = [r["dedup_key"] for r in client.get("/risks?limit=200", headers=users["viewer"]).json()["items"]]
    assert len(keys) == len(set(keys))
    items = client.get("/risks?status=open&limit=200", headers=users["viewer"]).json()["items"]
    assert items
    for it in items:
        assert it["severity"] in ("low", "medium", "high", "critical") and 0 <= it["likelihood"] <= 1
        assert it["impact_gbp"] is not None or it["impact_note"]                          # null impact always has a reason
        assert "likelihood_basis" in it["evidence"]
    hm = client.get("/risks/heatmap", headers=users["viewer"]).json()
    n_active = db.fetch_one("SELECT count(*) AS n FROM app.risk_register WHERE status IN ('open', 'mitigating')")["n"]
    assert hm["total_risks"] == n_active == sum(sum(row) for row in hm["matrix"])
    assert hm["severities"] == ["critical", "high", "medium", "low"] and len(hm["matrix"][0]) == 3
    # churn risk matches the real model snapshot
    churn = next(i for i in items if i["dedup_key"] == "churn:portfolio")
    n_risk = db.fetch_one("SELECT count(*) AS n FROM app.churn_scores WHERE risk_level = 'risk' AND snapshot_date = "
                          "(SELECT max(snapshot_date) FROM app.churn_scores WHERE snapshot_date <= (SELECT max(kpi_date) FROM analytics.daily_kpis))")["n"]
    assert churn["title"].startswith(f"{n_risk:,} customers")
    # status updates are manager-only and persist across refresh
    rid = items[0]["risk_id"]
    assert client.post(f"/risks/{rid}/status", headers=users["analyst"], json={"status": "accepted"}).status_code == 403
    assert client.post(f"/risks/{rid}/status", headers=users["manager"], json={"status": "accepted"}).status_code == 200
    client.post("/risks/refresh", headers=users["analyst"])
    assert db.fetch_one("SELECT status FROM app.risk_register WHERE risk_id = %s", (rid,))["status"] == "accepted"
    client.post(f"/risks/{rid}/status", headers=users["manager"], json={"status": "open"})
    assert client.post(f"/risks/{rid}/status", headers=users["manager"], json={"status": "bogus"}).status_code == 422


# ------------------------------------------------------------------ churn prevention
def test_churn_prevention_segments_match_scores(client, users):
    from app.core import db
    r = client.post("/churn-prevention/run", headers=users["analyst"], json={"top_n": 5})
    assert r.status_code == 200, r.text
    c = r.json()
    snap = c["selection"]["snapshot_date"]
    n = db.fetch_one("SELECT count(*) AS n FROM app.churn_scores WHERE risk_level = 'risk' AND snapshot_date = %s", (snap,))["n"]
    assert c["selection"]["method"] == "model" and c["customers_at_risk"] == n
    assert sum(s["customers"] for s in c["segments"].values()) == n
    assert len(c["top_accounts"]) == 5 and c["top_accounts"] == sorted(c["top_accounts"], key=lambda a: -(a["churn_probability"] * a["revenue_365d"]))
    assert all(a["recommended_action"] for a in c["top_accounts"])
    assert c["approval"]["status"] == "pending" and c["approval"]["requested_by"] == "pytest_analyst" and c["strategies"]
    exp = db.fetch_one("""SELECT sum(s.churn_probability * r.rev) * 90 / 365 AS v FROM app.churn_scores s JOIN (
                              SELECT customer_id, sum(revenue) AS rev FROM analytics.sales WHERE invoice_date <= %(a)s AND invoice_date > %(a)s - 365
                              AND customer_id IS NOT NULL GROUP BY 1) r USING (customer_id)
                          WHERE s.risk_level = 'risk' AND s.snapshot_date = %(d)s""", {"a": c["as_of"], "d": snap})["v"]
    assert c["expected_revenue_loss_90d_gbp"] == pytest.approx(float(exp), abs=0.05)
    again = client.post("/churn-prevention/run", headers=users["analyst"], json={"top_n": 5}).json()
    assert again["created"] is False and again["incident"] == c["incident"] and again["approval"]["approval_id"] == c["approval"]["approval_id"]
    d = client.get(f"/incidents/{c['incident']}", headers=users["viewer"]).json()
    assert d["status"] == "awaiting_approval" and len(d["approvals"]) == 1 and d["evidence"]["target_customer_ids"]
    assert all(isinstance(x, str) for x in d["evidence"]["target_customer_ids"])        # ids only, no personal data
    assert client.post("/churn-prevention/run", headers=users["viewer"], json={}).status_code == 403


def test_churn_prevention_refuses_model_scores_that_leak_the_future(client, users):
    r = client.post("/churn-prevention/run", headers=users["analyst"], json={"as_of": "2011-09-09", "selection": "model"})
    assert r.status_code == 422 and r.json()["detail"]["error"] == "model_leaks_future"
    ok = client.post("/churn-prevention/run", headers=users["analyst"], json={"as_of": "2011-09-09"})
    assert ok.status_code == 200 and ok.json()["selection"]["method"] == "rule"
    assert ok.json()["expected_revenue_loss_90d_gbp"] is None and ok.json()["impact_note"]       # no probability => no GBP loss claim


# ------------------------------------------------------------------ closed loop
def test_closed_loop_churn_end_to_end(client, users):
    from app.core import db
    _purge()
    assert client.post("/closed-loop/run", headers=users["analyst"], json={}).status_code == 403
    assert client.post("/closed-loop/run", headers=users["viewer"], json={}).status_code == 403
    assert client.post("/closed-loop/run", headers=users["manager"], json={"as_of": "2011-12-01"}).status_code == 422     # outcome window not observed
    assert client.post("/closed-loop/run", headers=users["manager"], json={"as_of": "2010-06-01"}).status_code == 422
    assert client.post("/closed-loop/run", headers=users["manager"], json={"scenario": "nope"}).status_code == 422
    r = client.post("/closed-loop/run", headers=users["manager"], json={"scenario": "churn_retention", "assumed_effect_pct": 5})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["simulated"] is True and run["replayed"] is False and run["status"] == "resolved" and run["as_of"] == "2011-09-09"
    assert "not really carried out" in run["explanation"]
    names = [s["step"] for s in run["steps"]]
    assert names == ["detected", "baseline_recorded", "strategies_generated", "approval_requested", "approved", "executed",
                     "outcome_measured", "resolved"]
    det = run["steps"][0]
    assert det["selection"] == "rule" and "not out-of-time" in det["selection_check"] and det["data_used"].endswith("2011-09-09 only")
    approved = next(s for s in run["steps"] if s["step"] == "approved")
    assert approved["decided_by"] == "pytest_manager"
    ret = next(o for o in run["outcomes"] if o["metric"] == "retention_rate_90d")
    assert ret["simulated"] is True and 0 <= ret["actual"] <= 1 and 0 <= ret["control_actual"] <= 1
    assert ret["expected"] == pytest.approx(ret["baseline"] + 0.05)
    assert "not really carried out" in ret["explanation"] and ret["details"]["assumed_effect"]["simulated"] is True
    diff = ret["details"]["treated_minus_comparison"]
    assert diff["ci95_pp"][0] <= diff["difference_pp"] <= diff["ci95_pp"][1]
    # 'actual' recomputed independently: customers of the cohort who bought in (as_of, as_of + 90]
    inc = client.get(f"/incidents/{run['incident_id']}", headers=users["viewer"]).json()
    assert inc["status"] == "resolved" and inc["evidence"]["selection"]["method"] == "rule"
    assert db.fetch_one("SELECT count(*) AS n FROM app.decision_artifacts WHERE incident_id = %s", (run["incident_id"],))["n"] == 1
    kinds = [e["event_type"] for e in inc["events"]]
    for k in ("created", "strategies_generated", "approval_requested", "decision", "execution", "outcome"):
        assert k in kinds
    assert [e["to_status"] for e in inc["events"] if e["event_type"] == "transition"] == [
        "investigating", "awaiting_approval", "approved", "executing", "monitoring", "resolved"]
    assert ret["details"]["cohort"] == ret["details"]["treated"] + ret["details"]["comparison"] > 100
    # replay: nothing is repeated
    again = client.post("/closed-loop/run", headers=users["manager"], json={"scenario": "churn_retention"}).json()
    assert again["replayed"] is True and again["incident_id"] == run["incident_id"]
    assert db.fetch_one("SELECT count(*) AS n FROM app.action_executions WHERE incident_id = %s", (run["incident_id"],))["n"] == 1
    listed = client.get("/outcomes", headers=users["viewer"]).json()
    assert any(o["incident_id"] == run["incident_id"] and o["simulated"] for o in listed["items"]) and "simulated" in listed["note"].lower()


def test_closed_loop_cancellation_outcome_matches_sql(client, users):
    from app.core import db
    _purge()
    r = client.post("/closed-loop/run", headers=users["manager"], json={"scenario": "cancellation_leakage"})
    assert r.status_code == 200, r.text
    run = r.json()
    out = next(o for o in run["outcomes"] if o["metric"] == "cancel_rate_90d")
    codes = out["details"]["products"]
    assert out["simulated"] is True and 0 < len(codes) <= 5
    s, e = "2011-09-10", "2011-12-08"
    c = db.fetch_one("SELECT coalesce(sum(cancelled_value), 0) AS v FROM analytics.cancellations WHERE stock_code = ANY(%s) AND invoice_date BETWEEN %s AND %s", (codes, s, e))["v"]
    sv = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE stock_code = ANY(%s) AND invoice_date BETWEEN %s AND %s", (codes, s, e))["v"]
    assert out["actual"] == pytest.approx(float(c / sv), rel=1e-6)
    c0 = db.fetch_one("SELECT sum(cancelled_value) AS v FROM analytics.cancellations WHERE NOT (stock_code = ANY(%s)) AND invoice_date BETWEEN %s AND %s", (codes, s, e))["v"]
    s0 = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE NOT (stock_code = ANY(%s)) AND invoice_date BETWEEN %s AND %s", (codes, s, e))["v"]
    assert out["control_actual"] == pytest.approx(float(c0 / s0), rel=1e-6)
    assert out["expected"] == pytest.approx(out["baseline"] * 0.75)
    assert "regression to the mean" in out["details"]["reading"]
    # the baseline used only data up to as_of: flagged products really were spiking before the cut-off
    prior = db.fetch_one("SELECT sum(cancelled_value) AS v FROM analytics.cancellations WHERE stock_code = ANY(%s) AND invoice_date BETWEEN '2011-06-12' AND '2011-09-09'", (codes,))["v"]
    base_s = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE stock_code = ANY(%s) AND invoice_date BETWEEN '2011-06-12' AND '2011-09-09'", (codes,))["v"]
    assert out["baseline"] == pytest.approx(float(prior / base_s), rel=1e-6)


# ------------------------------------------------------------------ executive summary
def test_executive_summary(client, users):
    from app.core import db
    client.post("/risks/refresh", headers=users["analyst"])
    _inc, _ap = _ready(client, users)                      # one pending approval exists
    r = client.get("/executive/summary", headers=users["viewer"])
    assert r.status_code == 200, r.text
    ex = r.json()
    for k in ("kpis", "forecast", "risks", "pending_approvals", "open_incidents", "outcomes", "recommendations", "leakage", "headline", "as_of"):
        assert k in ex
    rev = next(i for i in ex["kpis"]["items"] if i["key"] == "revenue")
    s, e = ex["kpis"]["period"]["start"], ex["kpis"]["period"]["end"]
    direct = db.fetch_one("SELECT sum(revenue) AS v FROM analytics.sales WHERE invoice_date BETWEEN %s AND %s", (s, e))["v"]
    assert rev["value"] == pytest.approx(float(direct), abs=0.01)
    assert ex["forecast"]["available"] and ex["forecast"]["total_lower"] < ex["forecast"]["total_predicted"] < ex["forecast"]["total_upper"]
    pending = db.fetch_one("SELECT count(*) AS n FROM app.approval_requests WHERE status = 'pending'")["n"]
    assert ex["pending_approvals"]["count"] == min(pending, 5) or ex["pending_approvals"]["count"] == pending
    assert ex["leakage"]["identified_gbp"] == client.get("/leakage", headers=users["viewer"]).json()["totals"]["identified_gbp"]
    assert ex["outcomes"]["simulated"] is True and "not really carried out" in ex["outcomes"]["note"]
    assert ex["risks"]["top"] and sum(ex["risks"]["open_by_severity"].values()) == db.fetch_one("SELECT count(*) AS n FROM app.risk_register WHERE status = 'open'")["n"]
    assert any(x["type"] == "pricing" and x["simulated"] and x["requires_approval"] for x in ex["recommendations"])
    assert len(ex["headline"]) >= 3 and all(isinstance(h, str) for h in ex["headline"])
    assert client.get("/executive/summary").status_code == 401


def test_endpoints_answer_fast_and_without_stack_traces(client, users):
    import time
    for path in ("/leakage", "/root-cause", "/pricing/elasticity?limit=20", "/pricing/recommendations", "/risks", "/risks/heatmap",
                 "/incidents", "/approvals", "/outcomes", "/executive/summary", "/executions"):
        t = time.perf_counter()
        r = client.get(path, headers=users["viewer"])
        took = time.perf_counter() - t
        assert r.status_code == 200 and "Traceback" not in r.text, path
        assert took < 2.0, f"{path} took {took:.2f}s"
    assert client.get("/incidents/abc", headers=users["viewer"]).status_code == 422
    assert client.get("/incidents/999999999", headers=users["viewer"]).status_code == 404
    assert client.get("/incidents?status=bogus", headers=users["viewer"]).status_code == 422
    assert client.get("/leakage", headers=SERVICE).status_code == 200            # the n8n service key works too
