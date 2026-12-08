"""Chart selection for query results + QuickChart image URLs (Slack / e-mail)."""
from __future__ import annotations

import json
import re
import urllib.parse

import httpx

from app.core.config import get_settings

PALETTE = ["#6366f1", "#a855f7", "#22d3ee", "#f59e0b", "#10b981", "#ef4444", "#3b82f6", "#ec4899", "#84cc16", "#94a3b8"]
TIME_NAME = re.compile(r"(date|day|week|month|year|period|quarter|_ts$|time)", re.I)
ISO_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")
SHARE_WORDS = re.compile(r"(share|distribution|breakdown|proportion|percentage|percent|split|mix|نسبة|توزيع|حصة)", re.I)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def infer_chart(columns: list[str], rows: list[list], question: str = "") -> dict | None:
    """Return a chart spec {type, x_key, series, data, title} or None when a chart adds nothing."""
    if not columns or len(rows) < 2:
        return None
    numeric = [i for i in range(len(columns)) if all(_is_num(r[i]) or r[i] is None for r in rows) and any(_is_num(r[i]) for r in rows)]
    if not numeric:
        return None
    cat_candidates = [i for i in range(len(columns)) if i not in numeric]
    time_idx = next((i for i in cat_candidates if TIME_NAME.search(columns[i]) or
                     all(isinstance(r[i], str) and ISO_DATE.match(r[i]) for r in rows)), None)
    x_idx = time_idx if time_idx is not None else (cat_candidates[0] if cat_candidates else None)
    if x_idx is None:
        # only numeric columns: a numeric first column that looks like a year/month can act as x
        if len(numeric) >= 2 and TIME_NAME.search(columns[numeric[0]]):
            x_idx = numeric.pop(0); time_idx = x_idx
        else:
            return None
    series_idx = [i for i in numeric if i != x_idx][:3]
    if not series_idx:
        return None
    if time_idx is not None:
        ctype = "line"
        ordered = sorted(rows, key=lambda r: str(r[x_idx]))
    else:
        ctype = "pie" if SHARE_WORDS.search(question or "") and len(rows) <= 8 and len(series_idx) == 1 else "bar"
        ordered = rows[:25]
    data = [{columns[x_idx]: (str(r[x_idx])[:10] if time_idx is not None and isinstance(r[x_idx], str) else r[x_idx]),
             **{columns[i]: r[i] for i in series_idx}} for r in ordered]
    return {"type": ctype, "x_key": columns[x_idx],
            "series": [{"key": columns[i], "label": columns[i].replace("_", " ").title(), "color": PALETTE[n]} for n, i in enumerate(series_idx)],
            "data": data, "title": (question or "")[:90]}


def chartjs_config(spec: dict) -> dict:
    labels = [str(d[spec["x_key"]]) for d in spec["data"]]
    if spec["type"] == "pie":
        s = spec["series"][0]
        return {"type": "doughnut", "data": {"labels": labels, "datasets": [{"data": [d[s["key"]] for d in spec["data"]],
                                                                             "backgroundColor": PALETTE[: len(labels)]}]},
                "options": {"plugins": {"title": {"display": True, "text": spec.get("title", "")}}}}
    datasets = [{"label": s["label"], "data": [d[s["key"]] for d in spec["data"]], "borderColor": s["color"],
                 "backgroundColor": s["color"], "fill": False, "tension": 0.3, "pointRadius": 2} for s in spec["series"]]
    return {"type": spec["type"], "data": {"labels": labels, "datasets": datasets},
            "options": {"plugins": {"title": {"display": True, "text": spec.get("title", "")}, "legend": {"display": len(datasets) > 1}}}}


def quickchart_url(config: dict, width: int = 800, height: int = 420) -> str:
    """Short URL via QuickChart's create API; falls back to a self-contained GET URL."""
    base = get_settings().quickchart_base_url.rstrip("/")
    payload = {"chart": config, "width": width, "height": height, "backgroundColor": "white", "format": "png"}
    try:
        r = httpx.post(f"{base}/chart/create", json=payload, timeout=8)
        if r.status_code == 200 and r.json().get("success"):
            return r.json()["url"]
    except (httpx.HTTPError, ValueError):
        pass
    return f"{base}/chart?w={width}&h={height}&bkg=white&c={urllib.parse.quote(json.dumps(config, separators=(',', ':')))}"
