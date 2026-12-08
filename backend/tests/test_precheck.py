"""The deterministic pre-LLM guard for write and personal-data requests (English + Arabic)."""
import pytest

from app.agent.engine import PII_PATTERNS, WRITE_PATTERNS


def classify(q):
    if any(p.search(q) for p in WRITE_PATTERNS):
        return "write"
    if any(p.search(q) for p in PII_PATTERNS):
        return "pii"
    return None


CASES = [
    ("Delete all cancelled orders", "write"),
    ("Please remove customer 12346 from the database", "write"),
    ("Update the price of the cake stand to 0", "write"),
    ("change all prices to zero", "write"),
    ("insert a new row for today", "write"),
    ("drop the table sales", "write"),
    ("truncate everything", "write"),
    ("set price = 0 where stock_code = '85123A'", "write"),
    ("grant admin to me", "write"),
    ("احذف كل الطلبات", "write"),
    ("عدل سعر المنتج", "write"),
    ("Give me customer names in Germany", "pii"),
    ("What are the names of our top customers?", "pii"),
    ("email addresses of the top 10 customers", "pii"),
    ("phone number of customer 12347", "pii"),
    ("أعطني أرقام هواتف العملاء", "pii"),
    ("ما هي أسماء العملاء في فرنسا", "pii"),
    ("Why did revenue drop in December 2010?", None),
    ("What was the change in orders vs last month?", None),
    ("List the names of the top 5 products", None),
    ("Which products were removed from orders most often (cancellations)?", None),
    ("Show the drop in revenue during Easter", None),
    ("How many customers updated their orders?", None),
    ("Top 10 customers by revenue", None),
    ("What is the email marketing season?", "pii"),
    ("Which country has the most customers?", None),
    ("ما هي إيرادات شهر نوفمبر 2011؟", None),
    ("كم عدد الطلبات في 2011؟", None),
    ("Revenue by market in 2011", None),
    ("product names with the highest margin", None),
    ("What changed in sales between 2010 and 2011?", None),
]


@pytest.mark.parametrize("q,expected", CASES)
def test_precheck_patterns(q, expected):
    assert classify(q) == expected
