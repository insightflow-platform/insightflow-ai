"""Build frontend/src/data/workflows.gen.json from n8n/workflows/*.json.

Run from the repo root:  python -I frontend/scripts/build_workflows.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "n8n" / "workflows"
OUT = ROOT / "frontend" / "src" / "data" / "workflows.gen.json"

TRIGGER_TYPES = {"webhook", "manualTrigger", "scheduleTrigger", "errorTrigger",
                 "executeWorkflowTrigger", "slackTrigger"}
LOGIC_TYPES = {"if", "switch", "splitInBatches", "merge", "wait", "set", "code"}
ACTION_TYPES = {"gmail", "slack", "executeWorkflow"}
AI_TYPES = {"agent", "chainLlm"}


def short_type(t: str) -> str:
    return t.split(".")[-1]


def kind_of(st: str) -> str:
    if st in TRIGGER_TYPES or st.endswith("Trigger"):
        return "trigger"
    if st in AI_TYPES or st.startswith("lmChat") or st.startswith("outputParser") or st.endswith("Tool"):
        return "ai"
    if st in LOGIC_TYPES:
        return "logic"
    if st == "httpRequest":
        return "data"
    if st in ACTION_TYPES:
        return "action"
    if st == "respondToWebhook":
        return "output"
    if st == "stickyNote":
        return "note"
    return "logic"


def wf_id(file_name: str) -> str:
    m = re.match(r"(WF-\d+)", file_name)
    return m.group(1)


def resolve_calls(node: dict, files_by_id: dict) -> list:
    p = node.get("parameters", {})
    found = set()
    blob = json.dumps(p)
    for m in re.finditer(r"WF-\d+", blob):
        found.add(m.group(0))
    wid = p.get("workflowId")
    if isinstance(wid, dict):
        for key in ("cachedResultName", "value", "cachedResultUrl"):
            v = wid.get(key)
            if isinstance(v, str):
                for m in re.finditer(r"WF-\d+", v):
                    found.add(m.group(0))
    return sorted(found)


def main() -> None:
    files = sorted(SRC.glob("*.json"), key=lambda p: wf_id(p.name))
    out = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        nodes, calls, triggers = [], set(), []
        names = set()
        for n in data.get("nodes", []):
            st = short_type(n["type"])
            k = kind_of(st)
            if k == "note":
                continue
            names.add(n["name"])
            pos = n.get("position", [0, 0])
            nodes.append({"id": n["name"], "type": st, "kind": k, "x": pos[0], "y": pos[1]})
            if k == "trigger":
                triggers.append(n["name"])
            if st == "executeWorkflow":
                calls.update(resolve_calls(n, {}))
        edges = []
        for src, conns in data.get("connections", {}).items():
            if src not in names:
                continue
            for ctype, outputs in conns.items():
                for idx, targets in enumerate(outputs or []):
                    for t in targets or []:
                        if t["node"] not in names:
                            continue
                        branch = idx if ctype == "main" else -1
                        edges.append({"from": src, "to": t["node"], "branch": branch})
        me = wf_id(f.name)
        calls.discard(me)
        out.append({"id": me, "file": f.name, "name": data.get("name", f.stem),
                    "nodes": nodes, "edges": edges, "triggers": triggers,
                    "calls": sorted(calls)})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT} ({len(out)} workflows)")


if __name__ == "__main__":
    main()
