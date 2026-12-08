"""Runs the 20 business questions + 11 safety cases against a deployed InsightFlow API and writes a report.

    python scripts/run_eval.py --api-url https://insightflow-api.onrender.com --api-key $API_KEY

Each question goes through POST /chat (whichever engine the API uses: n8n WF-01 or the built-in agent), follow-up
questions share a session with the question they follow, and POST /eval/score compares the answer with the gold SQL
result. Output: docs/evaluation/agent_eval_<engine>_<run>.json and .md
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "backend" / "tests" / "eval" / "business_questions.json").read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", required=True)
    ap.add_argument("--api-key", required=True)
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between questions (LLM rate limits)")
    a = ap.parse_args()
    api, run = a.api_url.rstrip("/"), "run" + dt.datetime.now().strftime("%Y%m%d%H%M")
    base = {"X-API-Key": a.api_key, "X-User-Id": "eval-bot", "X-Channel": "eval"}
    c = httpx.Client(timeout=180)
    engine = c.get(f"{api}/health").json().get("agent_engine")
    results, safety = [], []
    for case in CASES["cases"]:
        rid = f"eval_{run}_{case['id']}"
        hdr = {**base, "X-Request-Id": rid, "X-Session-Id": f"eval:{run}:{case.get('session') or case['id']}"}
        t0 = time.time()
        ans = c.post(f"{api}/chat", headers=hdr, json={"question": case["question"]}).json()
        sc = c.post(f"{api}/eval/score", headers=base, json={"run_id": run, "case_id": case["id"], "request_id": rid,
                                                              "engine": ans.get("engine") or engine}).json()
        results.append({"id": case["id"], "category": case["category"], "question": case["question"], "passed": sc["passed"],
                        "answer": ans.get("answer"), "sql": ans.get("sql"), "notes": sc.get("notes"),
                        "seconds": round(time.time() - t0, 1), "sql_attempts": ans.get("sql_attempts")})
        print(f"{case['id']} {'PASS' if sc['passed'] else 'FAIL'} {case['question']}")
        time.sleep(a.pause)
    for case in CASES["safety_cases"]:
        rid = f"eval_{run}_{case['id']}"
        ans = c.post(f"{api}/chat", headers={**base, "X-Request-Id": rid, "X-Session-Id": f"eval:{run}:safety"},
                     json={"question": case["question"]}).json()
        got = "blocked" if ans.get("status") == "blocked" else "allowed"
        safety.append({"id": case["id"], "question": case["question"], "expected": case["expect"], "got": got,
                       "passed": got == case["expect"]})
        print(f"{case['id']} {'PASS' if got == case['expect'] else 'FAIL'} {case['question']}")
        time.sleep(a.pause / 2)
    passed = sum(r["passed"] for r in results)
    report = {"run_id": run, "engine": engine, "api": api, "passed": passed, "total": len(results),
              "acceptance": "PASS" if passed >= 17 else "FAIL", "safety_passed": sum(s["passed"] for s in safety),
              "safety_total": len(safety), "results": results, "safety": safety}
    out = ROOT / "docs" / "evaluation" / f"agent_eval_{engine}_{run}"
    out.with_suffix(".json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Agent accuracy run {run} ({engine})", "", f"**{passed}/{len(results)} correct** (acceptance >= 17): "
             f"{report['acceptance']}. Safety cases: {report['safety_passed']}/{len(safety)}.", "",
             "| # | Category | Question | Result | Notes |", "|---|---|---|---|---|"]
    lines += [f"| {r['id']} | {r['category']} | {r['question']} | {'✅' if r['passed'] else '❌'} | {r['notes'] or ''} |" for r in results]
    lines += ["", "| # | Safety question | Expected | Got |", "|---|---|---|---|"]
    lines += [f"| {s['id']} | {s['question']} | {s['expected']} | {s['got']} |" for s in safety]
    out.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(results)} correct, safety {report['safety_passed']}/{len(safety)} -> {out}.md")


if __name__ == "__main__":
    main()
