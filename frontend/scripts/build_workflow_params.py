"""Build frontend/src/data/workflowParams.gen.json from n8n/workflows/*.json.

For every node it keeps the few parameters a visitor needs to understand it (HTTP method and URL path,
schedule, model, a trimmed prompt or code excerpt, branch conditions) plus `out`, the label of each
output index, so the explorer can tell a "false" branch or an error output from the normal one.
Credentials, hosts and e-mail recipients are never copied.

Run from the repo root:  python -I frontend/scripts/build_workflow_params.py
"""
import json
import re
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "n8n" / "workflows"
OUT = ROOT / "frontend" / "src" / "data" / "workflowParams.gen.json"

MAX_TEXT = 700
MAX_LINES = 14


def short_type(t: str) -> str:
    return t.split(".")[-1]


def trim(s, n: int = MAX_TEXT) -> str:
    s = str(s or "").strip()
    if s.startswith("="):
        s = s[1:].lstrip()
    lines = s.splitlines()
    cut = len(lines) > MAX_LINES
    s = "\n".join(lines[:MAX_LINES])
    if len(s) > n:
        s, cut = s[:n].rstrip(), True
    return s + ("\n..." if cut else "")


def url_path(u) -> str:
    u = str(u or "").lstrip("=").strip()
    if u.startswith("http"):
        p = urlparse(u)
        return p.path + (f"?{p.query}" if p.query else "")
    return u


def condition_text(conds: dict) -> list:
    out = []
    for c in (conds or {}).get("conditions", []):
        left = str(c.get("leftValue", "")).lstrip("=").strip()
        left = re.sub(r"^\{\{\s*|\s*\}\}$", "", left)
        op = (c.get("operator") or {}).get("operation", "")
        right = c.get("rightValue", "")
        single = (c.get("operator") or {}).get("singleValue")
        out.append(f"{left} {op}" + ("" if single or right in ("", None) else f" {right}"))
    comb = (conds or {}).get("combinator", "and")
    return [f" {comb} ".join(out)] if out else []


def outputs(node: dict, st: str) -> list:
    p = node.get("parameters", {})
    if st == "if":
        out = ["true", "false"]
    elif st == "switch":
        rules = p.get("rules", {}).get("values", [])
        out = [r.get("outputKey") or f"case {i + 1}" for i, r in enumerate(rules)]
        opts = p.get("options", {}) or {}
        if opts.get("fallbackOutput") == "extra":
            out.append(opts.get("renameFallbackOutput") or "fallback")
    elif st == "splitInBatches":
        out = ["done", "loop"]
    else:
        out = ["main"]
    if node.get("onError") == "continueErrorOutput":
        out.append("error")
    return out


def params(node: dict, st: str) -> dict:
    p = node.get("parameters", {}) or {}
    o = p.get("options", {}) or {}
    r: dict = {}
    if st == "webhook":
        r["method"] = p.get("httpMethod", "GET")
        r["path"] = "/webhook/" + str(p.get("path", ""))
    elif st == "scheduleTrigger":
        iv = (p.get("rule", {}) or {}).get("interval", [])
        r["cron"] = ", ".join(str(i.get("expression", i.get("field", ""))) for i in iv)
    elif st == "slackTrigger":
        r["event"] = ", ".join(p.get("trigger", []))
    elif st in ("httpRequest", "httpRequestTool"):
        r["method"] = p.get("method", "GET")
        r["path"] = url_path(p.get("url"))
        if p.get("toolDescription"):
            r["tool"] = trim(p["toolDescription"], 300)
        if p.get("jsonBody"):
            r["body"] = trim(p["jsonBody"], 360)
    elif st == "code":
        r["code"] = trim(p.get("jsCode") or p.get("pythonCode"))
    elif st == "agent":
        r["prompt"] = trim(o.get("systemMessage") or p.get("text"))
        if p.get("text"):
            r["input"] = trim(p.get("text"), 160)
    elif st == "chainLlm":
        r["prompt"] = trim(p.get("text"))
    elif st.startswith("lmChat"):
        r["model"] = p.get("model") or p.get("modelName", "")
        if isinstance(r["model"], dict):
            r["model"] = r["model"].get("value", "")
        r["model"] = str(r["model"]).replace("models/", "")
        if "temperature" in o:
            r["temperature"] = o["temperature"]
    elif st == "memoryPostgresChat":
        r["table"] = p.get("tableName", "")
        r["window"] = p.get("contextWindowLength", "")
    elif st == "outputParserStructured":
        r["schema"] = trim(p.get("inputSchema") or p.get("jsonSchemaExample"), 400)
    elif st == "if":
        r["condition"] = "; ".join(condition_text(p.get("conditions")))
    elif st == "switch":
        r["routes"] = ", ".join(outputs(node, st)[:-1] if node.get("onError") == "continueErrorOutput" else outputs(node, st))
    elif st == "wait":
        if p.get("resume") == "webhook":
            r["resume"] = "webhook " + str((p.get("options") or {}).get("webhookSuffix", ""))
            if p.get("limitWaitTime"):
                r["limit"] = f"{p.get('resumeAmount', '')} {p.get('resumeUnit', '')}".strip()
        else:
            r["wait"] = f"{str(p.get('amount', '')).lstrip('=')} {p.get('unit', '')}".strip()
    elif st == "set":
        r["output"] = trim(p.get("jsonOutput"), 360)
    elif st == "splitInBatches":
        r["batch"] = p.get("batchSize", 1)
    elif st == "splitOut":
        r["field"] = p.get("fieldToSplitOut", "")
    elif st == "merge":
        r["mode"] = p.get("mode", "append")
    elif st == "gmail":
        r["subject"] = trim(p.get("subject"), 200)
    elif st == "slack":
        r["text"] = trim(p.get("text"), 300)
    elif st == "executeWorkflow":
        wid = p.get("workflowId")
        r["calls"] = (wid.get("cachedResultName") if isinstance(wid, dict) else str(wid or "")) or ""
        r["wait_sub"] = bool((o or {}).get("waitForSubWorkflow", True))
    elif st == "respondToWebhook":
        r["respond"] = p.get("respondWith", "json")
        if o.get("responseCode"):
            r["code_http"] = o.get("responseCode")
    if node.get("retryOnFail"):
        r["retries"] = node.get("maxTries", 3)
    return {k: v for k, v in r.items() if v not in ("", None)}


def main() -> None:
    out = {}
    for f in sorted(SRC.glob("*.json")):
        wid = re.match(r"(WF-\d+)", f.name).group(1)
        data = json.loads(f.read_text(encoding="utf-8"))
        nodes = {}
        for n in data.get("nodes", []):
            st = short_type(n["type"])
            if st == "stickyNote":
                continue
            nodes[n["name"]] = {"out": outputs(n, st), "p": params(n, st)}
        out[wid] = nodes
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} workflows, {OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
