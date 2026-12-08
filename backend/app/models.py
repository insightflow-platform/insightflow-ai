"""Request bodies (Pydantic). Responses are plain dicts documented in docs/guides/api.md."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9:_\-.]*$")


class QueryIn(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)
    question: str | None = Field(default=None, max_length=2000)
    request_id: str | None = Field(default=None, max_length=120)


class DocSearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    k: int = Field(default=4, ge=1, le=10)


class AgentContextIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(min_length=1, max_length=120)
    user_id: str | None = Field(default=None, max_length=200)
    session_id: str | None = Field(default=None, max_length=255)
    channel: str | None = Field(default="n8n", max_length=20)


class FinalizeIn(AgentContextIn):
    answer: str = Field(default="", max_length=20000)
    engine: str = Field(default="n8n", max_length=20)
    status: str = Field(default="ok", max_length=30)
    latency_ms: int | None = None
    tools_used: list[str] | None = None


class ForecastIn(BaseModel):
    target: Literal["revenue", "units"] = "revenue"
    horizon_days: int = Field(default=30, ge=1, le=90)
    horizon: Literal[7, 30, 90] | None = Field(default=None, description="backtested 7/30/90-day view; overrides horizon_days")


class ChurnIn(BaseModel):
    top_n: int = Field(default=10, ge=1, le=50)
    risk_level: Literal["risk", "amber", "healthy"] | None = None
    country: str | None = Field(default=None, max_length=60)


class ExplainIn(BaseModel):
    model: Literal["churn", "forecast"] = "churn"
    customer_id: str | None = Field(default=None, max_length=20)
    target: Literal["revenue", "units"] = "revenue"


class AnomalyRunIn(BaseModel):
    date: dt.date | None = None
    test_scenario: Literal["drop", "spike"] | None = None
    reset_test: bool = False


class AnomalyPatchIn(BaseModel):
    explanation: str | None = Field(default=None, max_length=5000)
    notified: bool | None = None
    status: Literal["open", "acknowledged", "resolved"] | None = None


class ReportIn(BaseModel):
    period_start: dt.date
    period_end: dt.date
    payload: dict
    summary: str | None = Field(default=None, max_length=5000)
    chart_urls: dict | None = None
    report_type: str = "weekly_kpi"


class DeliveryIn(BaseModel):
    slack: str | None = None
    email: str | None = None
    details: dict | None = None


class AutomationRunIn(BaseModel):
    workflow: str = Field(min_length=1, max_length=80)
    status: Literal["success", "error", "skipped"]
    trigger: str | None = Field(default=None, max_length=40)
    duration_ms: int | None = None
    details: dict | None = None


class EvalScoreIn(BaseModel):
    run_id: str = Field(min_length=1, max_length=80)
    case_id: str = Field(min_length=1, max_length=20)
    request_id: str = Field(min_length=1, max_length=120)
    engine: str = Field(default="n8n", max_length=20)
