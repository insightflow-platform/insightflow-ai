"""Authentication.

Two kinds of callers:
  service  n8n (and other automations) send   X-API-Key: <API_KEY>
           optional X-User-Id / X-Session-Id / X-Channel / X-Request-Id describe the end user
  user     the web app sends                   Authorization: Bearer <JWT from /auth/login>
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, Request, status

from app.core.config import get_settings

PBKDF2_ROUNDS = 310_000


# ------------------------------------------------------------------ passwords (stdlib PBKDF2-SHA256)
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(rounds))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


# ------------------------------------------------------------------ JWT
def create_token(username: str, role: str, display_name: str) -> str:
    s = get_settings()
    now = int(time.time())
    payload = {"sub": username, "role": role, "name": display_name, "iat": now, "exp": now + s.jwt_expire_minutes * 60}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})


# ------------------------------------------------------------------ principal
@dataclass(frozen=True)
class Principal:
    kind: str           # "service" | "user"
    user_id: str        # username, or end-user id forwarded by n8n (e.g. slack:T1:U2)
    role: str           # "admin" | "analyst" | "service"
    channel: str        # web | slack | n8n | api | eval
    session_id: str | None = None
    request_id: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "service")


def _service_key_ok(provided: str | None) -> bool:
    expected = get_settings().api_key
    return bool(expected) and bool(provided) and hmac.compare_digest(provided.encode(), expected.encode())


def get_principal(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_session_id: str | None = Header(default=None),
    x_channel: str | None = Header(default=None),
    x_request_id: str | None = Header(default=None),
) -> Principal:
    if x_api_key is not None:
        if not _service_key_ok(x_api_key):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
        return Principal("service", (x_user_id or "n8n")[:200], "service", (x_channel or "n8n")[:20],
                         (x_session_id or None), (x_request_id or None))
    if authorization and authorization.lower().startswith("bearer "):
        try:
            claims = decode_token(authorization[7:].strip())
        except jwt.PyJWTError as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc
        # the role comes from the database on every request: a deleted or demoted user loses access immediately
        from app.core import db
        u = db.fetch_one("SELECT role FROM app.app_users WHERE username = %s", (claims["sub"],))
        if not u:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
        return Principal("user", claims["sub"], u["role"], "web")
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing credentials", headers={"WWW-Authenticate": "Bearer"})


def require_service(p: Principal = Depends(get_principal)) -> Principal:
    if p.kind != "service":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Service API key required")
    return p


def require_admin(p: Principal = Depends(get_principal)) -> Principal:
    if not p.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return p


# role ladder: viewer < analyst < manager < admin. "service" (n8n, API key) passes every check.
ROLE_RANK = {"viewer": 0, "analyst": 1, "manager": 2, "admin": 3, "service": 3}


def require_role(minimum: str):
    """Dependency factory: require_role('manager') lets manager, admin and the service key through."""
    need = ROLE_RANK[minimum]

    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if ROLE_RANK.get(p.role, -1) < need:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{minimum.capitalize()} role required")
        return p
    return dep


SERVICE_REQUESTER = "service:n8n"


def acting_user(p: Principal, minimum: str | None = None) -> tuple[str, str, str | None]:
    """Who is really acting -> (actor, role, via). A web user acts as themselves (via=None). The service key never acts
    with its own rank: it must forward X-User-Id naming a real app user, and that user's DB role is what is checked.
    `minimum=None` (used for requests) lets an unknown forwarded id through as actor 'service:n8n' with role 'service'."""
    if p.kind != "service":
        return p.user_id, p.role, None
    from app.core import db
    u = db.fetch_one("SELECT username, role FROM app.app_users WHERE username = %s", (p.user_id,))
    if not u:
        if minimum is None:
            return SERVICE_REQUESTER, "service", "service"
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The service key must forward X-User-Id naming an existing InsightFlow user")
    if minimum is not None and ROLE_RANK.get(u["role"], -1) < ROLE_RANK[minimum]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{minimum.capitalize()} role required for the forwarded user")
    return u["username"], u["role"], "service"


# ------------------------------------------------------------------ tiny in-memory rate limiter
class RateLimiter:
    """Sliding window per key. Good enough for a single API instance."""

    def __init__(self, limit: int, window_s: int):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        if len(self.hits) > 10_000:          # bound memory: drop keys whose window has expired
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.window]:
                del self.hits[k]
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, slow down")
        q.append(now)


login_limiter = RateLimiter(10, 300)          # per client IP
login_user_limiter = RateLimiter(10, 300)     # per username (an attacker rotating IPs is still capped)
chat_limiter = RateLimiter(30, 60)            # per user: /chat and ad-hoc /query
_DUMMY_HASH = hash_password("timing-equaliser")


def client_ip(request: Request) -> str:
    """The RIGHT-most X-Forwarded-For entry is the one added by our own proxy (Render / nginx); entries to its
    left are client-controlled and must not be trusted for rate limiting."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def verify_login(stored_hash: str | None, password: str) -> bool:
    """Constant work whether or not the user exists (no username enumeration by timing)."""
    if stored_hash is None:
        verify_password(password, _DUMMY_HASH)
        return False
    return verify_password(password, stored_hash)
