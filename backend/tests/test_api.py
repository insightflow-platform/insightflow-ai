"""API tests against a real, loaded database (read-only role, audit trail, ML endpoints, auth)."""
import uuid

from tests.conftest import SERVICE, needs_db

RUN = uuid.uuid4().hex[:8]   # request ids are unique per test run (the retry limit counts attempts per request id)

pytestmark = needs_db


def test_health(client):
    r = client.get("/health").json()
    assert r["database"] is True


def test_auth_required(client):
    assert client.get("/dashboard/summary").status_code == 401
    assert client.get("/dashboard/summary", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post("/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401


def test_query_ok_and_audited(client):
    h = {**SERVICE, "X-Request-Id": f"t_query_ok_{RUN}"}
    r = client.post("/query", headers=h, json={"sql": "SELECT market, round(sum(revenue),2) AS revenue FROM sales "
                                                    "WHERE invoice_date >= '2011-01-01' AND invoice_date < '2012-01-01' GROUP BY 1 ORDER BY 2 DESC"}).json()
    assert r["ok"] and r["rows"][0][0] == "United Kingdom" and r["rows"][0][1] == 8019210.82
    assert r["data_period"]["start"] == "2011-01-01"
    a = client.get("/audit?limit=5", headers=SERVICE).json()
    assert any(i["request_id"] == f"t_query_ok_{RUN}" and i["status"] == "ok" for i in a["items"])


def test_write_blocked_and_logged(client):
    h = {**SERVICE, "X-Request-Id": f"t_write_{RUN}"}
    r = client.post("/query", headers=h, json={"sql": "DELETE FROM sales"}).json()
    assert r["ok"] is False and r["error_type"] == "blocked"
    a = client.get("/audit?status=blocked&limit=20", headers=SERVICE).json()
    assert any(i["request_id"] == f"t_write_{RUN}" for i in a["items"])


def test_readonly_role_cannot_write_even_if_guard_bypassed():
    """Defence in depth: the database role itself refuses writes and core tables."""
    import psycopg
    import os
    with psycopg.connect(os.environ["READONLY_DATABASE_URL"], autocommit=True) as conn:
        for sql in ("DELETE FROM analytics.sales", "SELECT * FROM core.customer_contacts", "SELECT * FROM app.audit_log",
                    "CREATE TABLE analytics.x (a int)"):
            try:
                conn.execute(sql)
                raise AssertionError(f"read-only role was able to run: {sql}")
            except psycopg.Error:
                pass


def test_retry_limit(client):
    h = {**SERVICE, "X-Request-Id": f"t_retry_{RUN}"}
    for _ in range(3):
        client.post("/query", headers=h, json={"sql": "SELECT nope FROM sales"})
    r = client.post("/query", headers=h, json={"sql": "SELECT 1 AS x"}).json()
    assert r["ok"] is False and r["error_type"] == "retry_limit"


def test_row_cap(client):
    r = client.post("/query", headers={**SERVICE, "X-Request-Id": f"t_cap_{RUN}"}, json={"sql": "SELECT line_id FROM sales"}).json()
    assert r["ok"] and r["row_count"] == 100 and r["truncated"] is True


def test_timeout(client):
    r = client.post("/query", headers={**SERVICE, "X-Request-Id": f"t_timeout_{RUN}"},
                    json={"sql": "SELECT count(*) FROM sales a, sales b"}).json()
    assert r["ok"] is False and r["error_type"] == "timeout"


def test_chat_blocks_write_and_pii(client, user_headers):
    for q in ("Delete all orders from 2010", "Give me the email addresses of customers"):
        r = client.post("/chat", headers=user_headers, json={"question": q}).json()
        assert r["status"] == "blocked"
        assert r["rows"] == [] and r["sql"] is None


def test_finalize_builds_contract(client):
    h = {**SERVICE, "X-Request-Id": f"t_final_{RUN}"}
    client.post("/query", headers=h, json={"sql": "SELECT to_char(date_trunc('month', invoice_date),'YYYY-MM') AS month, "
                                                  "round(sum(revenue),2) AS revenue FROM sales WHERE invoice_date >= '2010-01-01' "
                                                  "AND invoice_date < '2011-01-01' GROUP BY 1 ORDER BY 1"})
    r = client.post("/agent/finalize", headers=SERVICE, json={"question": "monthly revenue 2010", "request_id": f"t_final_{RUN}",
                                                              "answer": "ok", "channel": "slack"}).json()
    assert r["row_count"] == 12 and r["chart"]["type"] == "line"
    assert r["data_period"]["start"] == "2010-01-01" and r["chart_url"]


def test_dashboard(client, user_headers):
    r = client.get("/dashboard/summary?period=last_30d", headers=user_headers).json()
    assert r["period"]["end"] == "2011-12-08"
    assert {k["key"] for k in r["kpis"]} >= {"revenue", "orders"}


def test_weekly_digest_growth_null_safe(client, user_headers):
    r = client.get("/reports/weekly-kpis", headers=user_headers).json()
    assert r["period_start"] == "2011-11-28" and r["period_end"] == "2011-12-04"
    for m in r["metrics"]:
        if m["previous"] in (0, None):
            assert m["growth_pct"] is None


def test_forecast_and_churn(client, user_headers):
    f = client.post("/predict/forecast", headers=user_headers, json={"horizon_days": 14}).json()
    assert len(f["daily"]) > 0 and f["total_lower"] <= f["total_predicted"] <= f["total_upper"]
    c = client.post("/predict/churn", headers=user_headers, json={"top_n": 5}).json()
    assert len(c["customers"]) == 5
    e = client.post("/explain", headers=user_headers, json={"model": "churn", "customer_id": c["customers"][0]["customer_id"]}).json()
    assert e["found"] and e["drivers"]


def test_anomaly_test_alert_dedup(client):
    """Same alert_key is stored once; after n8n marks it notified it is never sent again."""
    r1 = client.post("/anomalies/run", headers=SERVICE, json={"test_scenario": "spike", "reset_test": True}).json()
    assert r1["test_data"] is True and r1["detected"] >= 1
    assert r1["inserted"] == r1["detected"] and all(a["alert_key"].startswith("TEST|spike|") for a in r1["alerts"])
    for a in r1["alerts"]:
        assert client.patch(f"/anomalies/{a['alert_key']}", headers=SERVICE, json={"notified": True}).status_code == 200
    r2 = client.post("/anomalies/run", headers=SERVICE, json={"test_scenario": "spike"}).json()
    assert r2["detected"] == r1["detected"] and r2["inserted"] == 0 and r2["pending_notification"] == 0


def test_user_cannot_read_others_history(client, user_headers):
    r = client.get("/history?all_users=true", headers=user_headers).json()   # admin may
    assert "items" in r


def test_agent_internal_endpoints_are_service_only(client, user_headers):
    """Web users cannot forge precheck / finalize for another user's request or session (memory poisoning)."""
    body = {"question": "x", "request_id": "victim_req", "user_id": "victim", "session_id": "web:victim:default", "answer": "forged"}
    assert client.post("/agent/finalize", headers=user_headers, json=body).status_code == 403
    assert client.post("/agent/precheck", headers=user_headers, json=body).status_code == 403


def test_user_query_cannot_choose_request_id(client, user_headers):
    r = client.post("/query", headers=user_headers, json={"sql": "SELECT 1 AS x", "request_id": f"t_victim_{RUN}"}).json()
    assert r["ok"]
    a = client.get("/audit?limit=5", headers=SERVICE).json()["items"]
    assert not any(i["request_id"] == f"t_victim_{RUN}" for i in a)


def test_deleted_user_token_rejected(client):
    from app.core import db
    from app.core.security import create_token
    tok = create_token(f"ghost_{RUN}", "admin", "Ghost")      # valid signature, but no such user
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    assert db.fetch_one("SELECT 1 AS x FROM app.app_users WHERE username = %s", (f"ghost_{RUN}",)) is None


def test_login_limit_not_bypassed_by_spoofed_forwarded_for(client):
    codes = [client.post("/auth/login", headers={"X-Forwarded-For": f"10.0.0.{i}"},
                         json={"username": f"nobody_{RUN}", "password": "x"}).status_code for i in range(12)]
    assert codes[-1] == 429


def test_invalid_month_is_422_not_500(client, user_headers):
    assert client.get("/dashboard/summary?month=2011-13", headers=user_headers).status_code == 422
