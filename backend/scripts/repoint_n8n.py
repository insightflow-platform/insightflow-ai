"""Point every InsightFlow n8n workflow (WF-*) at a new public API URL and re-activate it.

Usage (inside the demo stack):
    docker compose -f docker-compose.demo.yml exec api python scripts/repoint_n8n.py https://<new>.trycloudflare.com
Needs N8N_API_URL and N8N_API_KEY in .env.
"""
import json
import os
import re
import sys

import httpx

OLD = re.compile(r"https://(?:[a-z0-9-]+\.trycloudflare\.com|insightflow-api\.onrender\.com)")
SETTINGS_KEYS = {"executionOrder", "saveDataErrorExecution", "saveDataSuccessExecution", "saveManualExecutions",
                 "saveExecutionProgress", "executionTimeout", "errorWorkflow", "timezone", "callerPolicy"}


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("usage: repoint_n8n.py https://<public-api-url>")
    new = sys.argv[1].rstrip("/")
    base = os.environ["N8N_API_URL"].rstrip("/") + "/api/v1"
    c = httpx.Client(headers={"X-N8N-API-KEY": os.environ["N8N_API_KEY"]}, timeout=60)
    wfs = c.get(f"{base}/workflows", params={"limit": 250}).raise_for_status().json()["data"]
    for w in sorted(wfs, key=lambda x: x["name"]):
        if not w["name"].startswith("WF-"):
            continue
        full = c.get(f"{base}/workflows/{w['id']}").raise_for_status().json()
        nodes = json.loads(OLD.sub(new, json.dumps(full["nodes"])))
        body = {"name": full["name"], "nodes": nodes, "connections": full["connections"],
                "settings": {k: v for k, v in (full.get("settings") or {}).items() if k in SETTINGS_KEYS}}
        c.put(f"{base}/workflows/{w['id']}", json=body).raise_for_status()
        msg = "updated"
        if w.get("active") and not w["name"].startswith("WF-06"):
            r = c.post(f"{base}/workflows/{w['id']}/activate")
            msg += ", active" if r.is_success else f", activate failed: {r.text[:120]}"
        print(f"{w['name'][:40]:40} {msg}")


if __name__ == "__main__":
    main()
