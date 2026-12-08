"""InsightFlow AI API (FastAPI)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import re
import uuid

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core import db
from app.core.config import get_settings
from app.core.security import hash_password
from app.routers import agent, data_pipeline, decisions, insights, mlops, reliability, system

log = logging.getLogger("insightflow")

_CID_OK = re.compile(r"^[A-Za-z0-9._:\-]{6,80}$")


async def correlation_middleware(request: Request, call_next):
    """Every request gets a correlation id (client-supplied X-Correlation-ID / X-Request-Id if well-formed)."""
    raw = request.headers.get("x-correlation-id") or request.headers.get("x-request-id") or ""
    cid = raw if _CID_OK.match(raw) else "cor_" + uuid.uuid4().hex[:16]
    request.state.correlation_id = cid
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = cid
    return response


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Record a sanitized error event and return a generic message with an error id (never a stack trace or SQL)."""
    from app.services.reliability import store
    from app.services.reliability.classifier import classify
    from app.services.reliability.errors import ServiceUnavailable
    cid = getattr(request.state, "correlation_id", None) or "cor_" + uuid.uuid4().hex[:16]
    cl = classify(exc)
    rec = await run_in_threadpool(
        lambda: store.record_error(exc, service="api", operation=f"{request.method} {request.url.path}", correlation_id=cid,
                                   context={"path": request.url.path, "method": request.method},
                                   persist=cl.code != "db_connectivity"))      # cannot store an event while the DB is down
    code = "internal_error"
    if cl.code == "db_connectivity" or isinstance(exc, ServiceUnavailable):
        status, detail, code = 503, "The service is temporarily unavailable. Please try again shortly.", "service_unavailable"
    elif cl.code == "missing_data":
        status, detail, code = 503, "This prediction is not available right now.", "prediction_unavailable"
    else:
        status, detail = 500, "An internal error occurred. Quote the error id when contacting support."
    return JSONResponse({"detail": detail, "code": code, "error_id": rec.error_id, "correlation_id": rec.correlation_id},
                        status_code=status, headers={"X-Correlation-ID": rec.correlation_id})


def bootstrap_admin() -> None:
    """Create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD if it does not exist yet."""
    s = get_settings()
    if not s.admin_password:
        log.warning("ADMIN_PASSWORD not set: no admin user bootstrapped")
        return
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role)
                  VALUES (%s, %s, %s, 'admin') ON CONFLICT (username) DO NOTHING""",
               (s.admin_username.strip().lower(), "Administrator", hash_password(s.admin_password)))


def check_settings() -> None:
    s = get_settings()
    missing = [n for n in ("api_key", "jwt_secret", "database_url", "readonly_database_url") if not getattr(s, n)]
    if missing:
        raise RuntimeError(f"Missing required settings: {', '.join(n.upper() for n in missing)}")
    if s.is_production and (len(s.jwt_secret) < 32 or len(s.api_key) < 24):
        raise RuntimeError("In production JWT_SECRET must be >= 32 chars and API_KEY >= 24 chars")


@asynccontextmanager
async def lifespan(_: FastAPI):
    check_settings()
    db.init_pools()
    bootstrap_admin()
    yield
    db.close_pools()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="InsightFlow AI API", version="1.0.0", lifespan=lifespan,
                  docs_url=None if s.is_production else "/docs", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.middleware("http")(correlation_middleware)
    app.include_router(system.router)
    app.include_router(agent.router)
    app.include_router(insights.router)
    app.include_router(decisions.router)
    app.include_router(reliability.router)
    app.include_router(mlops.router)
    app.include_router(data_pipeline.router)
    return app


app = create_app()
