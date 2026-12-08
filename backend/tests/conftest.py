"""Test setup. DB-backed tests need DATABASE_URL / READONLY_DATABASE_URL (a loaded database, see docs/guides/deployment.md);
they are skipped otherwise. A repo-root .env.local.test file is read if present."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
env_file = BACKEND.parent / ".env.local.test"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
os.environ.setdefault("API_KEY", "test-service-key-0123456789abcdef")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-0123456789abcdef0123456789")
os.environ.setdefault("ADMIN_PASSWORD", "admin-test-pass")
os.environ["GROQ_API_KEY"] = ""          # tests never call a real LLM
os.environ["GEMINI_API_KEY"] = ""
os.environ["N8N_CHAT_WEBHOOK_URL"] = ""
os.environ["AGENT_ENGINE"] = "builtin"

HAS_DB = bool(os.environ.get("DATABASE_URL") and os.environ.get("READONLY_DATABASE_URL"))
needs_db = pytest.mark.skipif(not HAS_DB, reason="DATABASE_URL / READONLY_DATABASE_URL not set")
SERVICE = {"X-API-Key": os.environ["API_KEY"]}


@pytest.fixture(scope="session")
def client():
    if not HAS_DB:
        pytest.skip("database not configured")
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def user_headers(client):
    """A dedicated admin account for the tests (independent of the deployment's ADMIN_PASSWORD)."""
    from app.core import db
    from app.core.security import hash_password
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES ('pytest_admin', 'Pytest', %s, 'admin')
                  ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash""", (hash_password("pytest-pass-123"),))
    r = client.post("/auth/login", json={"username": "pytest_admin", "password": "pytest-pass-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
