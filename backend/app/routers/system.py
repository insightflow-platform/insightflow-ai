"""Health, login, customer detail and chart helper endpoints."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.agent import tools
from app.core import db
from app.core.config import get_settings
from app.core.security import (Principal, client_ip, create_token, get_principal, hash_password, login_limiter,
                               login_user_limiter, require_admin, require_role, verify_login)
from app.models import LoginIn
from app.services import llm
from app.services.charts import quickchart_url
from app.services.reliability import store

router = APIRouter()


@router.get("/health", tags=["system"])
def health():
    s = get_settings()
    try:
        db.fetch_one("SELECT 1 AS ok")
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    from app.agent.engine import engine_name
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "llm_configured": llm.available(),
            "embeddings_configured": bool(s.gemini_api_key), "agent_engine": engine_name(),
            "n8n_api_configured": bool(s.n8n_api_url and s.n8n_api_key)}


@router.post("/auth/login", tags=["auth"])
def login(body: LoginIn, request: Request):
    username = body.username.strip().lower()
    login_limiter.check(client_ip(request))
    login_user_limiter.check(username)
    u = db.fetch_one("SELECT username, display_name, password_hash, role FROM app.app_users WHERE username = %s", (username,))
    if not verify_login(u["password_hash"] if u else None, body.password):
        raise HTTPException(401, "Invalid username or password")
    return {"access_token": create_token(u["username"], u["role"], u["display_name"]), "token_type": "bearer",
            "user": {"username": u["username"], "display_name": u["display_name"], "role": u["role"]}}


@router.post("/auth/guest", tags=["auth"])
def guest_login(request: Request):
    """Public demo: a read-only `viewer` session with no password. The `guest` row is forced to viewer every time,
    so it can never be used to act. NOTE (later): this exposes all read-only data to anyone."""
    import secrets
    login_limiter.check(client_ip(request))
    db.execute(
        "INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES ('guest', 'Guest', %s, 'viewer') "
        "ON CONFLICT (username) DO UPDATE SET role = 'viewer'",
        (hash_password(secrets.token_urlsafe(32)),),
    )
    return {"access_token": create_token("guest", "viewer", "Guest"), "token_type": "bearer",
            "user": {"username": "guest", "display_name": "Guest", "role": "viewer"}}


@router.get("/auth/me", tags=["auth"])
def me(p: Principal = Depends(get_principal)):
    return {"username": p.user_id, "role": p.role, "kind": p.kind, "channel": p.channel}


@router.get("/customers/{customer_id}", tags=["customers"])
def customer_detail(customer_id: str, _: Principal = Depends(get_principal)):
    out = tools.tool_explain_customer(customer_id)
    if not out.get("found"):
        raise HTTPException(404, out["message"])
    return out


class ChartIn(BaseModel):
    config: dict
    width: int = 800
    height: int = 420


@router.post("/charts/quickchart", tags=["charts"])
def chart(body: ChartIn, _: Principal = Depends(get_principal)):
    return {"url": quickchart_url(body.config, body.width, body.height)}


# ------------------------------------------------------------------ user management (admin)
class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    role: Literal["viewer", "analyst", "manager", "admin"]
    password: str = Field(min_length=12, max_length=256)


class UserPatch(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=120)
    role: Literal["viewer", "analyst", "manager", "admin"] | None = None
    password: str | None = Field(None, min_length=12, max_length=256)


@router.get("/users", tags=["users"])
def list_users(_: Principal = Depends(require_admin)):
    rows = db.fetch_all("SELECT username, display_name, role, created_at FROM app.app_users ORDER BY username")
    return {"users": [{**r, "created_at": r["created_at"].isoformat() if r.get("created_at") else None} for r in rows]}


@router.post("/users", tags=["users"], status_code=201)
def create_user(body: UserIn, p: Principal = Depends(require_admin)):
    if db.fetch_one("SELECT 1 AS x FROM app.app_users WHERE username = %s", (body.username,)):
        raise HTTPException(409, "User already exists")
    db.execute("INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)",
               (body.username, body.display_name, hash_password(body.password), body.role))
    store.audit(p.user_id, "user_create", "user", body.username, role=p.role, details={"new_role": body.role})
    return {"username": body.username, "display_name": body.display_name, "role": body.role}


@router.patch("/users/{username}", tags=["users"])
def update_user(username: str, body: UserPatch, p: Principal = Depends(require_admin)):
    u = db.fetch_one("SELECT username, role FROM app.app_users WHERE username = %s", (username,))
    if not u:
        raise HTTPException(404, "User not found")
    if body.role and body.role != "admin" and u["role"] == "admin":
        if username == p.user_id:
            raise HTTPException(409, "You cannot remove your own admin role")
        if db.fetch_one("SELECT count(*) AS n FROM app.app_users WHERE role = 'admin'")["n"] <= 1:
            raise HTTPException(409, "At least one admin must remain")
    sets, args = [], []
    if body.display_name:
        sets.append("display_name = %s"); args.append(body.display_name)
    if body.role:
        sets.append("role = %s"); args.append(body.role)
    if body.password:
        sets.append("password_hash = %s"); args.append(hash_password(body.password))
    if not sets:
        raise HTTPException(422, "Nothing to update")
    db.execute(f"UPDATE app.app_users SET {', '.join(sets)} WHERE username = %s", (*args, username))
    store.audit(p.user_id, "user_update", "user", username, role=p.role,
                details={"role": body.role, "display_name": bool(body.display_name), "password_changed": bool(body.password)})
    return {"username": username, "updated": [s.split(" =")[0] for s in sets]}


# ------------------------------------------------------------------ fault-injection report (from the last real run)
FAULT_REPORT = Path(__file__).resolve().parents[3] / "docs" / "evaluation" / "fault_injection.json"


@router.get("/reliability/fault-injection/results", tags=["reliability"])
def fault_results(_: Principal = Depends(require_role("manager"))):
    if not FAULT_REPORT.exists():
        raise HTTPException(404, "No fault-injection run has been recorded yet")
    return json.loads(FAULT_REPORT.read_text(encoding="utf-8"))
