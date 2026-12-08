"""Deterministic answers without any LLM: common questions (English and Arabic) map to fixed SQL templates or to the
trained ML models. Only whitelisted integers (year, month, limit) are ever placed into the SQL, and the SQL still goes
through the same guard, read-only role and audit log as agent SQL. Returns None when a question is not recognised,
so the caller can try the LLM agent next."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent import tools
from app.services.query_runner import QueryContext, run_query

MONTHS = {
    "january": 1, "jan": 1, "يناير": 1, "february": 2, "feb": 2, "فبراير": 2, "march": 3, "mar": 3, "مارس": 3,
    "april": 4, "apr": 4, "ابريل": 4, "أبريل": 4, "إبريل": 4, "may": 5, "مايو": 5, "june": 6, "jun": 6, "يونيو": 6,
    "july": 7, "jul": 7, "يوليو": 7, "august": 8, "aug": 8, "أغسطس": 8, "اغسطس": 8, "september": 9, "sep": 9, "sept": 9,
    "سبتمبر": 9, "october": 10, "oct": 10, "أكتوبر": 10, "اكتوبر": 10, "november": 11, "nov": 11, "نوفمبر": 11,
    "december": 12, "dec": 12, "ديسمبر": 12,
}
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _has(q: str, *words: str) -> bool:
    return any(w in q for w in words)


@dataclass
class Period:
    year: int | None = None
    month: int | None = None

    def where(self, col: str = "invoice_date") -> str:
        if self.year and self.month:
            return f"WHERE date_trunc('month', {col}) = make_date({self.year}, {self.month}, 1)"
        if self.year:
            return f"WHERE extract(year FROM {col}) = {self.year}"
        return ""

    def label(self, ar: bool) -> str:
        if self.year and self.month:
            return f"{self.year}-{self.month:02d}"
        if self.year:
            return str(self.year)
        return "كل الفترة (ديسمبر 2009 - ديسمبر 2011)" if ar else "the whole dataset (Dec 2009 - Dec 2011)"


def _period(q: str) -> Period:
    p = Period()
    m = re.search(r"\b(2009|2010|2011)\b", q)
    if m:
        p.year = int(m.group(1))
    m = re.search(r"\b(2009|2010|2011)-(\d{1,2})\b", q)
    if m:
        p.year, p.month = int(m.group(1)), int(m.group(2))
    else:
        for name, num in MONTHS.items():
            if re.search(rf"(?<![a-z؀-ۿ]){re.escape(name)}(?![a-z؀-ۿ])", q):
                p.month = num
                break
        if p.month and not p.year:
            p.year = 2011
    return p


def _top_n(q: str, default: int = 5) -> int:
    m = re.search(r"\b(?:top|best|اعلى|أعلى|افضل|أفضل|اكبر|أكبر)\s*(\d{1,2})\b", q) or re.search(r"\b(\d{1,2})\b(?!\d)", q)
    n = int(m.group(1)) if m and not re.fullmatch(r"20\d\d", m.group(1)) else default
    return max(1, min(n, 20))


def _gbp(v) -> str:
    return f"£{float(v or 0):,.2f}"


def _sql(sql: str, ctx: QueryContext) -> dict:
    r = run_query(sql, ctx, timeout_ms=20000)  # fixed trusted SQL; free-tier Postgres can need >5 s on a cold cache
    if not r.get("ok"):
        raise RuntimeError(r.get("message") or "query failed")
    return r


def _rows(r: dict) -> list[list]:
    return r.get("rows") or []


def match(question: str, ctx: QueryContext) -> dict | None:
    """Return {"answer", "kind", optional "columns"/"rows"} or None when not recognised."""
    ar = bool(re.search(r"[؀-ۿ]", question))
    q = question.lower().translate(AR_DIGITS)
    # explanations and comparisons need reasoning: leave them to the LLM agent / root-cause tools
    if _has(q, "why", "compare", "compared", "versus", " vs", "reason", "explain", "ليه", "لماذا", "ليش", "قارن", "مقارنة", "سبب", "اشرح"):
        return None
    per = _period(q)

    # ---- ML: forecast (no LLM)
    if _has(q, "forecast", "predict", "projection", "next week", "next month", "توقع", "تنبؤ", "الجاي", "القادم", "الاسبوع الجاي", "الشهر الجاي"):
        target = "units" if _has(q, "unit", "quantity", "وحد", "كمي") else "revenue"
        m = re.search(r"(\d{1,2})\s*(?:day|يوم|ايام|أيام)", q)
        days = int(m.group(1)) if m else 30 if _has(q, "month", "شهر") else 7 if _has(q, "week", "اسبوع", "أسبوع") else 14
        days = max(1, min(days, 90))
        f = tools.tool_forecast(target, days)
        unit = "units" if target == "units" else "GBP"
        tot = f"{f['total_predicted']:,.0f}" if target == "units" else _gbp(f["total_predicted"])
        lo = f"{f['total_lower']:,.0f}" if target == "units" else _gbp(f["total_lower"])
        hi = f"{f['total_upper']:,.0f}" if target == "units" else _gbp(f["total_upper"])
        rows = [[d["date"], round(d["predicted"], 2), round(d["lower"], 2), round(d["upper"], 2)] for d in f["daily"]]
        ans = (f"توقع موديل XGBoost لـ {('الوحدات المباعة' if target == 'units' else 'الإيرادات')} في الـ {days} يوم بعد {f['origin']}: "
               f"حوالي {tot} (المدى المتوقع {lo} إلى {hi}). أيام السبت والإجازات متوقعة صفر."
               if ar else
               f"XGBoost forecast of {target} for the {days} days after {f['origin']}: about {tot} {'' if unit == 'GBP' else unit}"
               f" (range {lo} to {hi}). Saturdays and holidays are forecast as 0.")
        return {"kind": "ml_forecast", "answer": ans, "columns": ["date", "predicted", "lower", "upper"], "rows": rows}

    # ---- ML: churn (no LLM)
    if _has(q, "churn", "at risk", "at-risk", "likely to leave", "تسرب", "معرض", "معرضين", "خطر", "هيسيب", "يسيبونا", "مغادرة"):
        n = _top_n(q, 10)
        c = tools.tool_churn(n, "risk", None)
        lv = c["levels"]
        rows = [[x["customer_id"], x["country"], x["churn_probability"], x["lifetime_revenue"], x["last_order"]] for x in c["customers"]]
        ans = (f"حسب موديل التسرب (احتمال عدم الشراء خلال 90 يوم، بتاريخ {c['snapshot_date']}): {lv.get('risk', 0)} عميل في خطر عالي، "
               f"{lv.get('amber', 0)} متوسط، {lv.get('healthy', 0)} سليم. الجدول فيه أعلى {len(rows)} عملاء خطورة."
               if ar else
               f"Churn model (probability of no order in the next 90 days, as of {c['snapshot_date']}): {lv.get('risk', 0)} customers "
               f"high risk, {lv.get('amber', 0)} amber, {lv.get('healthy', 0)} healthy. The table lists the top {len(rows)} at-risk customers.")
        return {"kind": "ml_churn", "answer": ans,
                "columns": ["customer_id", "country", "churn_probability", "lifetime_revenue", "last_order"], "rows": rows}

    # ---- anomalies
    if _has(q, "anomal", "unusual", "spike", "شاذ", "غير طبيعي", "غريب", "انحراف"):
        a = tools.tool_anomalies(30)
        items = a.get("alerts") or []
        rows = [[i.get("alert_date"), i.get("metric"), i.get("scope"), i.get("direction"), i.get("deviation_pct")] for i in items]
        ans = (f"تم رصد {len(items)} حالة غير طبيعية في آخر 30 يوم من البيانات (حتى {a['as_of']})." if ar
               else f"{len(items)} anomalies detected in the last 30 days of data (up to {a['as_of']}).")
        return {"kind": "ml_anomalies", "answer": ans, "columns": ["date", "metric", "scope", "direction", "deviation_pct"], "rows": rows}

    is_top = _has(q, "top", "best", "highest", "most", "largest", "اعلى", "أعلى", "اكثر", "أكثر", "افضل", "أفضل", "اكبر", "أكبر")
    rev_words = ("revenue", "sales", "sold", "income", "ايراد", "إيراد", "مبيعات", "دخل")

    # ---- top N by revenue
    if is_top:
        n = _top_n(q)
        dim = None
        if _has(q, "countr", "market", "دول", "بلد", "دولة"):
            dim, col, lab_en, lab_ar = "country", "country", "countries", "الدول"
        elif _has(q, "product", "item", "منتج", "منتجات", "صنف"):
            dim, col, lab_en, lab_ar = "product", "description", "products", "المنتجات"
        elif _has(q, "customer", "client", "عميل", "عملاء", "زبون", "زباين"):
            dim, col, lab_en, lab_ar = "customer", "customer_id", "customers", "العملاء"
        if dim:
            extra = "AND customer_id IS NOT NULL" if dim == "customer" else ""
            w = per.where()
            w = (w + f" {extra}") if w else (f"WHERE customer_id IS NOT NULL" if extra else "")
            r = _sql(f"SELECT {col} AS {dim}, round(sum(revenue)::numeric, 2) AS revenue, count(DISTINCT invoice_no) AS orders "
                     f"FROM sales {w} GROUP BY {col} ORDER BY revenue DESC LIMIT {n}", ctx)
            rs = _rows(r)
            listing = "، ".join(f"{x[0]} ({_gbp(x[1])})" for x in rs[:5]) if ar else ", ".join(f"{x[0]} ({_gbp(x[1])})" for x in rs[:5])
            ans = (f"أعلى {len(rs)} {lab_ar} في الإيرادات خلال {per.label(True)}: {listing}." if ar
                   else f"Top {len(rs)} {lab_en} by revenue in {per.label(False)}: {listing}.")
            return {"kind": "sql_top", "answer": ans}

    # ---- monthly trend
    if _has(q, "by month", "per month", "monthly", "each month", "trend", "شهري", "كل شهر", "بالشهر", "الشهور"):
        r = _sql(f"SELECT to_char(date_trunc('month', invoice_date), 'YYYY-MM') AS month, round(sum(revenue)::numeric, 2) AS revenue, "
                 f"count(DISTINCT invoice_no) AS orders FROM sales {per.where()} GROUP BY 1 ORDER BY 1", ctx)
        rs = _rows(r)
        best = max(rs, key=lambda x: x[1]) if rs else None
        ans = (f"الإيرادات الشهرية لـ {per.label(True)}: {len(rs)} شهر، أعلى شهر {best[0]} بـ {_gbp(best[1])}." if ar and best
               else f"Monthly revenue for {per.label(False)}: {len(rs)} months; best month {best[0]} with {_gbp(best[1])}." if best
               else ("لا توجد بيانات لهذه الفترة." if ar else "No data for that period."))
        return {"kind": "sql_trend", "answer": ans}

    # ---- single KPIs
    if _has(q, "average order", "aov", "avg order", "متوسط الطلب", "متوسط قيمة", "متوسط الفاتورة"):
        r = _sql(f"SELECT round((sum(revenue) / nullif(count(DISTINCT invoice_no), 0))::numeric, 2) AS avg_order_value "
                 f"FROM sales {per.where()}", ctx)
        v = _rows(r)[0][0]
        return {"kind": "sql_kpi", "answer": (f"متوسط قيمة الطلب في {per.label(True)}: {_gbp(v)}." if ar
                                              else f"Average order value in {per.label(False)}: {_gbp(v)}.")}
    if _has(q, "how many order", "number of order", "orders", "عدد الطلبات", "كام طلب", "الطلبات", "عدد الفواتير"):
        r = _sql(f"SELECT count(DISTINCT invoice_no) AS orders FROM sales {per.where()}", ctx)
        v = _rows(r)[0][0]
        return {"kind": "sql_kpi", "answer": (f"عدد الطلبات في {per.label(True)}: {int(v):,}." if ar
                                              else f"Number of orders in {per.label(False)}: {int(v):,}.")}
    if _has(q, "how many customer", "number of customer", "عدد العملاء", "كام عميل"):
        r = _sql(f"SELECT count(DISTINCT customer_id) AS customers FROM sales {per.where()}", ctx)
        v = _rows(r)[0][0]
        return {"kind": "sql_kpi", "answer": (f"عدد العملاء المسجلين في {per.label(True)}: {int(v):,}." if ar
                                              else f"Registered customers in {per.label(False)}: {int(v):,}.")}
    if _has(q, *rev_words):
        r = _sql(f"SELECT round(sum(revenue)::numeric, 2) AS revenue, count(DISTINCT invoice_no) AS orders FROM sales {per.where()}", ctx)
        v, o = _rows(r)[0]
        return {"kind": "sql_kpi", "answer": (f"إجمالي الإيرادات في {per.label(True)}: {_gbp(v)} من {int(o):,} طلب." if ar
                                              else f"Total revenue in {per.label(False)}: {_gbp(v)} from {int(o):,} orders.")}
    return None


SUPPORTED = {
    "en": ("I could not get an AI answer right now, but these work without AI: total revenue (e.g. 'revenue in 2011', "
           "'sales in November 2011'), orders, customers, average order value, top countries / products / customers, "
           "monthly revenue trend, revenue forecast, churn risk and anomalies. The dashboards and predictions pages also work."),
    "ar": ("مقدرتش أجيب رد من الذكاء الاصطناعي دلوقتي، بس الأسئلة دي شغالة من غيره: إجمالي الإيرادات (مثلاً: إيرادات 2011، مبيعات نوفمبر 2011)، "
           "عدد الطلبات، عدد العملاء، متوسط قيمة الطلب، أعلى الدول / المنتجات / العملاء، الإيرادات الشهرية، توقع الإيرادات، "
           "العملاء المعرضين للتسرب، والحالات غير الطبيعية. صفحات الداشبورد والتوقعات شغالة كمان."),
}
