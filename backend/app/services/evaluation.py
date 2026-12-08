"""Scores an agent answer (stored in app.query_history) against a gold SQL result.

A case passes when the key facts of the gold result (numbers and labels, see match rules in
tests/eval/business_questions.json) appear in the agent's own result table or in its answer text.
Numbers match within 0.5% (or 0.1 percentage points for percentages; a ratio 0.0254 also matches 2.54%).
"""
from __future__ import annotations

import re
from decimal import Decimal

from app.core import db
from app.services.query_runner import to_jsonable

NUM_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _numbers_in_text(text: str) -> list[float]:
    out = []
    for m in NUM_RE.findall(text or ""):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _close(a: float, b: float, percent: bool = False) -> bool:
    if abs(a - b) <= 0.01 or abs(a - b) <= 0.005 * max(abs(a), abs(b)):
        return True
    # percentages: 0.1 point tolerance, and a ratio (0.0254) also matches a percent (2.54)
    return percent and (abs(a - b) <= 0.1 or abs(a * 100 - b) <= 0.1)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def gold_result(sql: str) -> tuple[list[str], list[list]]:
    with db.readonly_conn() as conn, conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        cur = conn.execute(sql)
        return [d.name for d in cur.description], [[to_jsonable(v) for v in r] for r in cur.fetchall()]


def key_facts(match: str, rows: list[list]) -> tuple[list[float], list[str]]:
    def num(v):
        return float(v) if isinstance(v, (int, float, Decimal)) else None
    if not rows:
        return [], []
    if match == "scalar":
        return [num(rows[0][0])], []
    if match == "top1":
        return [num(rows[0][1])], [str(rows[0][0])]
    if match == "set":
        return [num(r[1]) for r in rows], [str(r[0]) for r in rows]
    if match == "series":
        return [num(r[1]) for r in rows], []
    raise ValueError(match)


def score(match: str, gold_rows: list[list], answer: str, result_rows: list[list], percent: bool = False) -> dict:
    nums, labels = key_facts(match, gold_rows)
    pool_nums = _numbers_in_text(answer)
    pool_text = _norm(answer)
    for r in result_rows or []:
        for v in r:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                pool_nums.append(float(v))
            elif v is not None:
                pool_text += " | " + _norm(v)
                pool_nums.extend(_numbers_in_text(str(v)))
    missing_nums = [n for n in nums if n is not None and not any(_close(p, n, percent) for p in pool_nums)]
    missing_labels = [l for l in labels if _norm(l) not in pool_text]
    return {"passed": not missing_nums and not missing_labels, "missing_numbers": missing_nums, "missing_labels": missing_labels}


def score_case(case: dict, request_id: str) -> dict:
    _, gold_rows = gold_result(case["gold_sql"])
    h = db.fetch_one("SELECT answer, sql_text, result, status FROM app.query_history WHERE request_id = %s", (request_id,))
    expected = {"match": case["match"], "rows": gold_rows[:20]}
    if not h:
        return {"passed": False, "expected": expected, "actual": None, "notes": "no answer recorded for this request_id"}
    rows = (h["result"] or {}).get("rows", [])
    res = score(case["match"], gold_rows, h["answer"] or "", rows, case.get("percent", False))
    notes = None if res["passed"] else f"missing numbers {res['missing_numbers']} labels {res['missing_labels']}"
    return {"passed": res["passed"], "expected": expected, "actual": {"answer": h["answer"], "rows": rows[:20], "status": h["status"]},
            "sql": h["sql_text"], "notes": notes}
