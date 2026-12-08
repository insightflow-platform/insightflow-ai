"""Run the 25-scenario fault-injection suite and write docs/evaluation/fault_injection.json + .md.

Usage (from backend/):   ..\\.venv\\Scripts\\python.exe scripts\\run_fault_injection.py

The report is built only from what pytest actually executed (outcome, duration, the 'actual' text and attempt counts the tests
recorded). If the suite cannot run at all (collection error, no database) nothing is written and the exit code is non-zero.
Scenarios whose endpoints do not exist yet are reported as skipped, with the reason, never as passed.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
OUT_DIR = ROOT / "docs" / "evaluation"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

import pytest  # noqa: E402

NAME_RE = re.compile(r"^test_s(\d+)_(.+)$")


class Collector:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        rep = outcome.get_result()
        m = NAME_RE.match(item.name)
        if not m:
            return
        sid = f"S{int(m.group(1)):02d}"
        row = self.rows.setdefault(sid, {
            "id": sid, "scenario": m.group(2).replace("_", " "), "status": None, "expected": None, "actual": None,
            "attempts": None, "duration_s": 0.0, "reason": None})
        doc = (item.function.__doc__ or "").strip()
        exp = doc.split("Expected:", 1)[1].strip() if "Expected:" in doc else doc
        row["expected"] = re.sub(r"\s+", " ", exp)
        row["duration_s"] = round(row["duration_s"] + rep.duration, 3)
        props = dict(rep.user_properties or [])
        if "fi_actual" in props:
            row["actual"] = props["fi_actual"]
        if "fi_attempts" in props:
            row["attempts"] = props["fi_attempts"]
        if rep.when == "setup" and rep.skipped:
            row["status"], row["reason"] = "skipped", _skip_reason(rep)
        elif rep.when == "setup" and rep.failed:
            row["status"], row["actual"] = "fail", f"setup error: {_crash(rep)}"
        elif rep.when == "call":
            if rep.skipped:
                row["status"], row["reason"] = "skipped", _skip_reason(rep)
            elif rep.failed:
                row["status"] = "fail"
                row["actual"] = (row["actual"] or "") + (" | " if row["actual"] else "") + f"ASSERTION: {_crash(rep)}"
            elif rep.passed:
                row["status"] = "pass"


def _skip_reason(rep) -> str:
    lr = rep.longrepr
    text = lr[2] if isinstance(lr, tuple) else str(lr)
    return text.replace("Skipped: ", "")


def _crash(rep) -> str:
    rc = getattr(rep.longrepr, "reprcrash", None)
    return (rc.message if rc else str(rep.longrepr))[:400].replace("\n", " ")


def main() -> int:
    col = Collector()
    started = dt.datetime.now(dt.UTC)
    code = pytest.main(["tests/test_fault_injection.py", "-q", "-p", "no:cacheprovider", "--no-header"], plugins=[col])
    finished = dt.datetime.now(dt.UTC)
    rows = [col.rows[k] for k in sorted(col.rows)]
    if not rows or code in (2, 3, 4):          # interrupted / internal error / usage error / nothing collected
        print(f"fault-injection suite did not run (pytest exit code {code}); no report written", file=sys.stderr)
        return int(code) or 1
    for r in rows:
        if r["status"] is None:
            r["status"] = "fail"
            r["actual"] = r["actual"] or "scenario did not complete"
        if r["status"] == "skipped":
            r["actual"] = f"skipped: {r['reason']}"
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("pass", "fail", "skipped")}
    report = {
        "generated_at": finished.isoformat(), "started_at": started.isoformat(), "suite": "backend/tests/test_fault_injection.py",
        "environment": {"python": platform.python_version(), "pytest": pytest.__version__, "platform": platform.platform(),
                        "database": "local PostgreSQL 16 (real), providers replaced by httpx.MockTransport, retry waits use an injected clock"},
        "totals": {"scenarios": len(rows), **counts, "pytest_exit_code": int(code)},
        "note": "Built from the pytest run itself. 'skipped' = the endpoint under test does not exist in the app yet (another agent's feature); "
                "it activates automatically once the route exists.",
        "scenarios": rows,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "fault_injection.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "fault_injection.md").write_text(_markdown(report), encoding="utf-8")
    print(f"wrote fault_injection.json and fault_injection.md in {OUT_DIR}: {counts}")
    return 0 if counts["fail"] == 0 else 1


def _cell(s) -> str:
    return str("" if s is None else s).replace("|", "\\|").replace("\n", " ")


def _markdown(rep: dict) -> str:
    t = rep["totals"]
    lines = ["# Fault-injection results", "",
             f"Generated {rep['generated_at']} from a real run of `{rep['suite']}`.", "",
             f"**{t['scenarios']} scenarios: {t['pass']} passed, {t['fail']} failed, {t['skipped']} skipped.**", "",
             f"Environment: {rep['environment']['database']}. Python {rep['environment']['python']}, pytest {rep['environment']['pytest']}.", "",
             rep["note"], "",
             "| # | Scenario | Result | Attempts | Duration (s) | Expected | Actual |", "|---|---|---|---|---|---|---|"]
    for r in rep["scenarios"]:
        lines.append(f"| {r['id']} | {_cell(r['scenario'])} | {r['status'].upper()} | {_cell(r['attempts'])} | {r['duration_s']} | "
                     f"{_cell(r['expected'])} | {_cell(r['actual'])} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
