"""Decision-layer endpoints (v2): leakage, root cause, what-if, pricing, risk radar, incidents, approvals, executions,
outcomes, closed loop, executive summary, churn prevention. Business rules live in app.services.decisions."""
from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator

from app.core.security import Principal, acting_user, get_principal, require_role
from app.services.decisions import (churn_prevention, closed_loop, executive, leakage, lifecycle, pricing, risk_radar,
                                    root_cause, whatif)
from app.services.decisions.common import DecisionError

router = APIRouter()

STATUSES = Literal["detected", "investigating", "awaiting_approval", "approved", "executing", "monitoring", "resolved",
                   "rejected", "failed", "escalated"]
KEY = Field(min_length=8, max_length=120, pattern=r"^[A-Za-z0-9:_\-.]+$")


def _call(fn, *args, **kwargs):
    """Run a service function; business-rule errors become clean JSON errors (no stack traces)."""
    try:
        return fn(*args, **kwargs)
    except DecisionError as exc:
        raise HTTPException(exc.status, detail={"error": exc.code or "error", "message": exc.message, **exc.extra}) from exc


# ------------------------------------------------------------------ request bodies
class WhatIfIn(BaseModel):
    target: Literal["revenue", "units"] = "revenue"
    horizon_days: int = Field(30, ge=1, le=56)
    demand_change_pct: float = Field(0.0, ge=-90, le=200)
    discount_pct: float = Field(0.0, ge=0, le=60)
    elasticity: float | None = Field(None, ge=-10, le=0, description="user-supplied price elasticity; omit to use the pooled estimate")
    market_change_pct: dict[str, float] = Field(default_factory=dict, description="e.g. {'Europe': -10}")

    @field_validator("market_change_pct")
    @classmethod
    def _markets(cls, v: dict[str, float]):
        for k, x in v.items():
            if k not in whatif.MARKETS:
                raise ValueError(f"unknown market {k!r}; use {list(whatif.MARKETS)}")
            if not -90 <= x <= 200:
                raise ValueError("market change must be between -90 and 200 percent")
        return v


class IncidentIn(BaseModel):
    incident_type: Literal["churn_risk", "cancellation_spike", "revenue_drop", "discount_leakage", "product_decline",
                           "pricing_opportunity", "anomaly", "other"]
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(None, max_length=2000)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    impact_gbp: float | None = Field(None, ge=0, le=1e9)
    impact_note: str | None = Field(None, max_length=500)
    scope: dict = Field(default_factory=dict)
    evidence: dict = Field(default_factory=dict)
    as_of: dt.date | None = None
    dedup_key: str | None = Field(None, min_length=3, max_length=200, pattern=r"^[A-Za-z0-9:_\-.|]+$",
                                  description="repeating a create with the same key returns the existing incident")

    @field_validator("scope", "evidence")
    @classmethod
    def _small(cls, v: dict):
        import json
        if len(json.dumps(v, default=str)) > 20000:
            raise ValueError("too large (max 20 kB)")
        return v


class TransitionIn(BaseModel):
    to: STATUSES
    note: str | None = Field(None, max_length=500)


class ApprovalIn(BaseModel):
    incident_id: int = Field(gt=0)
    strategy_id: int = Field(gt=0)
    idempotency_key: str = KEY
    deadline_hours: int = Field(48, ge=1, le=720)
    reviewer_role: Literal["manager", "admin"] = "manager"
    rationale: str | None = Field(None, max_length=1000)


class DecideIn(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str | None = Field(None, max_length=1000)


class ExecuteIn(BaseModel):
    approval_id: int = Field(gt=0)
    idempotency_key: str = KEY


class ResolveExecIn(BaseModel):
    state: Literal["succeeded", "failed"]
    note: str | None = Field(None, max_length=500)


class ClosedLoopIn(BaseModel):
    scenario: Literal["churn_retention", "cancellation_leakage"] = "churn_retention"
    as_of: dt.date | None = Field(None, description="historical cut-off, default 2011-09-09")
    assumed_effect_pct: float | None = Field(None, ge=0, le=100, description="ASSUMED effect (retention uplift in points, or cancel-rate reduction in %)")
    run_key: str | None = Field(None, min_length=8, max_length=120, pattern=r"^[A-Za-z0-9:_\-.]+$")


class ChurnRunIn(BaseModel):
    as_of: dt.date | None = None
    selection: Literal["auto", "model", "rule"] = "auto"
    top_n: int = Field(10, ge=1, le=50)
    idempotency_key: str | None = Field(None, min_length=8, max_length=120, pattern=r"^[A-Za-z0-9:_\-.]+$")
    request_approval: bool = True


class PricingRequestIn(BaseModel):
    price_change_pct: float = Field(5.0, ge=1, le=20)
    idempotency_key: str | None = Field(None, min_length=8, max_length=120, pattern=r"^[A-Za-z0-9:_\-.]+$")
    deadline_hours: int = Field(72, ge=1, le=720)


class RiskStatusIn(BaseModel):
    status: Literal["open", "mitigating", "accepted", "resolved"]


# ------------------------------------------------------------------ analysis (read-only)
@router.get("/leakage", tags=["decisions"])
def get_leakage(days: int = Query(90, ge=14, le=365), end: dt.date | None = None, _: Principal = Depends(get_principal)):
    return leakage.leakage_report(end, days)


@router.get("/root-cause", tags=["decisions"])
def get_root_cause(metric: Literal["revenue", "orders", "units", "est_profit"] = "revenue", start: dt.date | None = None,
                   end: dt.date | None = None, compare_start: dt.date | None = None, compare_end: dt.date | None = None,
                   _: Principal = Depends(get_principal)):
    return _call(root_cause.analyze, metric, start, end, compare_start, compare_end)


@router.post("/whatif/simulate", tags=["decisions"])
def whatif_simulate(body: WhatIfIn, _: Principal = Depends(require_role("analyst"))):
    return _call(whatif.simulate, body.target, body.horizon_days, body.demand_change_pct, body.discount_pct, body.elasticity,
                 body.market_change_pct)


@router.get("/pricing/elasticity", tags=["decisions"])
def get_elasticity(stock_code: str | None = Query(None, max_length=30), status: Literal["ok", "insufficient_data"] | None = None,
                   limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0), _: Principal = Depends(get_principal)):
    return _call(pricing.elasticity, stock_code, status, limit, offset)


@router.get("/pricing/recommendations", tags=["decisions"])
def get_price_recommendations(limit: int = Query(10, ge=1, le=100), price_change_pct: float = Query(5.0, ge=1, le=20),
                              _: Principal = Depends(get_principal)):
    return pricing.recommendations(limit, price_change_pct)


@router.post("/pricing/recommendations/{stock_code}/request-approval", tags=["decisions"], status_code=201)
def request_price_change(stock_code: str, body: PricingRequestIn, p: Principal = Depends(require_role("analyst"))):
    if not re.fullmatch(r"[A-Za-z0-9 ]{1,30}", stock_code):
        raise HTTPException(422, "invalid stock code")
    return _call(pricing.request_change, stock_code, price_change_pct=body.price_change_pct, actor=p.user_id,
                 idempotency_key=body.idempotency_key, deadline_hours=body.deadline_hours)


# ------------------------------------------------------------------ risk radar
@router.get("/risks", tags=["decisions"])
def get_risks(status: Literal["open", "mitigating", "accepted", "resolved"] | None = None,
              category: Literal["leakage", "churn", "forecast", "anomaly", "data_quality", "operations"] | None = None,
              severity: Literal["low", "medium", "high", "critical"] | None = None, limit: int = Query(50, ge=1, le=200),
              _: Principal = Depends(get_principal)):
    return risk_radar.list_risks(status, category, severity, limit)


@router.post("/risks/refresh", tags=["decisions"])
def refresh_risks(_: Principal = Depends(require_role("analyst"))):
    return _call(risk_radar.refresh)


@router.get("/risks/heatmap", tags=["decisions"])
def risks_heatmap(_: Principal = Depends(get_principal)):
    return risk_radar.heatmap()


@router.post("/risks/{risk_id}/status", tags=["decisions"])
def set_risk_status(risk_id: int, body: RiskStatusIn, _: Principal = Depends(require_role("manager"))):
    return _call(risk_radar.set_status, risk_id, body.status)


# ------------------------------------------------------------------ incidents
@router.get("/incidents", tags=["decisions"])
def get_incidents(status: STATUSES | None = None, incident_type: str | None = Query(None, max_length=40),
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), _: Principal = Depends(get_principal)):
    return lifecycle.list_incidents(status, incident_type, limit, offset)


@router.post("/incidents", tags=["decisions"], status_code=201)
def create_incident(body: IncidentIn, response: Response, p: Principal = Depends(require_role("analyst"))):
    inc, created = _call(lifecycle.create_incident, incident_type=body.incident_type, title=body.title, description=body.description,
                         severity=body.severity, source="api", dedup_key=body.dedup_key, as_of=body.as_of, scope=body.scope,
                         evidence=body.evidence, impact_gbp=body.impact_gbp, impact_note=body.impact_note, actor=p.user_id)
    if not created:
        response.status_code = 200
    return {"created": created, "incident": lifecycle.get_incident(inc["incident_id"])}


@router.get("/incidents/{incident_id}", tags=["decisions"])
def get_incident(incident_id: int, _: Principal = Depends(get_principal)):
    return _call(lifecycle.get_incident, incident_id)


@router.post("/incidents/{incident_id}/transition", tags=["decisions"])
def incident_transition(incident_id: int, body: TransitionIn, p: Principal = Depends(require_role("analyst"))):
    return _call(lifecycle.transition, incident_id, body.to, actor=p.user_id, role=p.role, note=body.note)


@router.post("/incidents/{incident_id}/strategies/generate", tags=["decisions"])
def generate_strategies(incident_id: int, p: Principal = Depends(require_role("analyst"))):
    return _call(lifecycle.generate_strategies, incident_id, p.user_id)


# ------------------------------------------------------------------ approvals
@router.get("/approvals", tags=["decisions"])
def get_approvals(status: Literal["pending", "approved", "rejected", "expired", "cancelled"] | None = None,
                  incident_id: int | None = Query(None, gt=0), limit: int = Query(50, ge=1, le=200),
                  _: Principal = Depends(get_principal)):
    return lifecycle.list_approvals(status, incident_id, limit)


@router.post("/approvals", tags=["decisions"], status_code=201)
def create_approval(body: ApprovalIn, response: Response, p: Principal = Depends(require_role("analyst"))):
    actor, _role, _via = acting_user(p)
    ap, created = _call(lifecycle.request_approval, incident_id=body.incident_id, strategy_id=body.strategy_id, actor=actor,
                        idempotency_key=body.idempotency_key, deadline_hours=body.deadline_hours, reviewer_role=body.reviewer_role,
                        rationale=body.rationale)
    if not created:
        response.status_code = 200
    return {"created": created, "duplicate": not created, "approval": ap}


@router.post("/approvals/{approval_id}/decide", tags=["decisions"])
def decide_approval(approval_id: int, body: DecideIn, p: Principal = Depends(require_role("manager"))):
    actor, role, via = acting_user(p, "manager")        # a service call is judged by the forwarded user's real role
    ap, applied = _call(lifecycle.decide, approval_id, body.decision, actor=actor, role=role, comment=body.comment, via=via)
    return {"applied": applied, "duplicate": not applied, "approval": ap}


# ------------------------------------------------------------------ executions and outcomes
@router.post("/executions", tags=["decisions"], status_code=201)
def create_execution(body: ExecuteIn, response: Response, p: Principal = Depends(require_role("manager"))):
    actor, _role, via = acting_user(p, "manager")
    ex, created = _call(lifecycle.execute, body.approval_id, body.idempotency_key, actor, via=via)
    if not created:
        response.status_code = 200
    return {"created": created, "duplicate": not created, "execution": ex}


@router.get("/executions", tags=["decisions"])
def get_executions(incident_id: int | None = Query(None, gt=0), limit: int = Query(50, ge=1, le=200), _: Principal = Depends(get_principal)):
    return lifecycle.list_executions(incident_id, limit)


@router.post("/executions/{execution_id}/resolve", tags=["decisions"])
def resolve_execution(execution_id: int, body: ResolveExecIn, p: Principal = Depends(require_role("manager"))):
    return _call(lifecycle.resolve_execution, execution_id, body.state, p.user_id, body.note)


@router.get("/outcomes", tags=["decisions"])
def get_outcomes(limit: int = Query(50, ge=1, le=200), _: Principal = Depends(get_principal)):
    return lifecycle.list_outcomes(limit)


@router.post("/closed-loop/run", tags=["decisions"])
def run_closed_loop(body: ClosedLoopIn, p: Principal = Depends(require_role("manager"))):
    actor, role, _via = acting_user(p, "manager")
    return _call(closed_loop.run, scenario=body.scenario, as_of=body.as_of, assumed_effect_pct=body.assumed_effect_pct,
                 run_key=body.run_key, actor=actor, role=role)


# ------------------------------------------------------------------ summary and churn prevention
@router.get("/executive/summary", tags=["decisions"])
def executive_summary(_: Principal = Depends(get_principal)):
    return _call(executive.summary)


@router.post("/churn-prevention/run", tags=["decisions"])
def run_churn_prevention(body: ChurnRunIn, p: Principal = Depends(require_role("analyst"))):
    return _call(churn_prevention.run, as_of=body.as_of, selection=body.selection, top_n=body.top_n, actor=p.user_id,
                 idempotency_key=body.idempotency_key, request_approval=body.request_approval)
