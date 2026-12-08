"""User management (admin only) and the persisted fault-injection report."""
from __future__ import annotations

import uuid

from tests.conftest import needs_db


def _token(username: str, role: str) -> dict:
    from app.core import db
    from app.core.security import create_token, hash_password
    db.execute("""INSERT INTO app.app_users (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)
                  ON CONFLICT (username) DO UPDATE SET role = EXCLUDED.role""", (username, username, hash_password("x" * 16), role))
    return {"Authorization": f"Bearer {create_token(username, role, username)}"}


@needs_db
def test_user_admin_flow(client, user_headers):
    name = "pytest_u_" + uuid.uuid4().hex[:6]
    r = client.post("/users", json={"username": name, "display_name": "T", "role": "viewer", "password": "short"}, headers=user_headers)
    assert r.status_code == 422                                   # password too short
    r = client.post("/users", json={"username": name, "display_name": "T", "role": "viewer", "password": "a-long-password-1"}, headers=user_headers)
    assert r.status_code == 201, r.text
    assert client.post("/users", json={"username": name, "display_name": "T", "role": "viewer", "password": "a-long-password-1"},
                       headers=user_headers).status_code == 409
    assert any(u["username"] == name for u in client.get("/users", headers=user_headers).json()["users"])
    r = client.patch(f"/users/{name}", json={"role": "manager"}, headers=user_headers)
    assert r.status_code == 200 and "role" in r.json()["updated"]
    assert "password_hash" not in str(client.get("/users", headers=user_headers).json())
    from app.core import db
    db.execute("DELETE FROM app.app_users WHERE username = %s", (name,))


@needs_db
def test_non_admin_cannot_manage_users(client):
    h = _token("pytest_mgr_users", "manager")
    assert client.get("/users", headers=h).status_code == 403
    assert client.post("/users", json={"username": "zz_nope", "display_name": "x", "role": "admin", "password": "a-long-password-1"},
                       headers=h).status_code == 403


@needs_db
def test_cannot_drop_own_admin_role(client, user_headers):
    r = client.patch("/users/pytest_admin", json={"role": "viewer"}, headers=user_headers)
    assert r.status_code == 409


@needs_db
def test_fault_results_served_to_managers_only(client):
    assert client.get("/reliability/fault-injection/results", headers=_token("pytest_viewer_fi", "viewer")).status_code == 403
    r = client.get("/reliability/fault-injection/results", headers=_token("pytest_mgr_fi", "manager"))
    assert r.status_code == 200 and r.json()["totals"]["scenarios"] == 25
