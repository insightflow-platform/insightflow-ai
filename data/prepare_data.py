"""Phase 1 - inspect, clean and model the UCI Online Retail II dataset.

Source: https://archive.ics.uci.edu/dataset/502/online+retail+ii  (CC BY 4.0)
        Chen, D. (2012). Online Retail II. UCI Machine Learning Repository.
        A UK-based, registered, non-store online retailer of all-occasion gift-ware.
        Many customers are wholesalers. 1,067,371 invoice lines, 2009-12-01 .. 2011-12-09.

Run:   python data/prepare_data.py            (downloads the source once, ~46 MB)
Out:   data/cleaned/*.csv.gz                  tables loaded into Supabase
       data/cleaned/data_quality_report.json  every cleaning rule with its row count

Every rule here is documented in docs/business/data_dictionary.md.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW_CSV = ROOT / "raw" / "online_retail_II.csv.gz"
OUT = ROOT / "cleaned"
SOURCE_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"

# --------------------------------------------------------------------------- rules
POSTAGE = {"POST", "DOT", "C2"}
FEES = {"BANK CHARGES", "AMAZONFEE", "CRUK"}
MANUAL = {"M", "ADJUST", "ADJUST2", "B"}
DISCOUNT = {"D"}
OTHER_EXACT = {"S", "TEST001", "TEST002", "PADS"}

EUROPE = {"Austria", "Belgium", "Channel Islands", "Cyprus", "Czech Republic", "Denmark", "EIRE", "Finland", "France",
          "Germany", "Greece", "Iceland", "Italy", "Lithuania", "Malta", "Netherlands", "Norway", "Poland", "Portugal",
          "Spain", "Sweden", "Switzerland", "European Community"}

# first matching family wins (order matters: "CHRISTMAS CANDLE" is seasonal, "CAKE TIN" is kitchen)
FAMILIES: list[tuple[str, list[str]]] = [
    ("Christmas & Seasonal", ["CHRISTMAS", "XMAS", "ADVENT", "EASTER", "SANTA", "REINDEER", "SNOWFLAKE", "HALLOWEEN", "NATIVITY"]),
    ("Candles & Lighting", ["CANDLE", "T-LIGHT", "TLIGHT", "TEALIGHT", "LANTERN", "LAMP", "INCENSE", "LIGHTS", "LIGHT "]),
    ("Jewellery & Accessories", ["NECKLACE", "BRACELET", "EARRING", " RING", "CHARM", "BEAD", "DIAMANTE", "HAIR", "PURSE",
                                 "BROOCH", "KEYRING", "KEY RING", "SCARF", "UMBRELLA", "SUNGLASSES"]),
    ("Kitchen & Dining", ["MUG", " CUP", "BOWL", "PLATE", "TEA", "COFFEE", "CUTLERY", "CAKE", "BAKING", "JUG", "DISH", "TRAY",
                          "KITCHEN", "APRON", "NAPKIN", "LUNCH", "BOTTLE", "SPOON", "TUMBLER", "GLASS", "COASTER",
                          "JAM ", "RECIPE", "OVEN", "PANTRY", "BEAKER", "STRAW", "PICNIC"]),
    ("Bags & Storage", ["BAG", "BOX", " TIN", "TINS", "BASKET", "JAR", "STORAGE", "HAMPER", "CRATE", "SHOPPER", "TRUNK"]),
    ("Stationery & Cards", ["CARD", "PAPER", "WRAP", "NOTEBOOK", "PENCIL", " PEN", "STICKER", "ENVELOPE", "CALENDAR",
                            "BOOK", "TAPE", "MAGNET", "GIFT TAG", "RIBBON", "ERASER", "RUBBER", "STAMP", "CHALK", "DIARY"]),
    ("Toys & Party", ["TOY", "DOLL", "PARTY", "GAME", "PUZZLE", " KIT", "BALLOON", "SPACEBOY", "CHILDREN", "CHILDS",
                      "CRAYON", "JIGSAW", "SKITTLES", "BUNTING", "BUBBLE", "SOLDIER", "TEDDY", "BABY", "DOMINO", "PLAYING"]),
    ("Garden & Outdoor", ["GARDEN", "BIRD", "WATERING", "PLANTER", "PARASOL", "FLOWER POT", "PLANT", "HERB", "DOORMAT"]),
    ("Home Decor", ["FRAME", "MIRROR", "CLOCK", "CUSHION", "SIGN", "WALL", "HOOK", "DOOR", "DECORATION", "GARLAND",
                    "HANGING", "ORNAMENT", " MAT", "VASE", "TILE", "DRAWER", "CABINET", "HEART", "WREATH", "THROW",
                    "BLANKET", "HOLDER", "PLAQUE", "SHELF", "CURTAIN", "QUILT", "CHAIR", "STOOL", "TABLE"]),
]

UK_HOLIDAYS = [
    ("2009-12-25", "2009-12-25", "Christmas Day"), ("2009-12-28", "2009-12-28", "Boxing Day (substitute)"),
    ("2010-01-01", "2010-01-01", "New Year's Day"), ("2010-04-02", "2010-04-02", "Good Friday"),
    ("2010-04-05", "2010-04-05", "Easter Monday"), ("2010-05-03", "2010-05-03", "Early May bank holiday"),
    ("2010-05-31", "2010-05-31", "Spring bank holiday"), ("2010-08-30", "2010-08-30", "Summer bank holiday"),
    ("2010-12-27", "2010-12-27", "Christmas Day (substitute)"), ("2010-12-28", "2010-12-28", "Boxing Day (substitute)"),
    ("2011-01-03", "2011-01-03", "New Year's Day (substitute)"), ("2011-04-22", "2011-04-22", "Good Friday"),
    ("2011-04-25", "2011-04-25", "Easter Monday"), ("2011-04-29", "2011-04-29", "Royal Wedding bank holiday"),
    ("2011-05-02", "2011-05-02", "Early May bank holiday"), ("2011-05-30", "2011-05-30", "Spring bank holiday"),
    ("2011-08-29", "2011-08-29", "Summer bank holiday"), ("2011-12-26", "2011-12-26", "Christmas Day (substitute)"),
]

FIRST = ["Oliver", "Jack", "Harry", "George", "Charlie", "Thomas", "James", "William", "Daniel", "Samuel", "Emily",
         "Olivia", "Sophie", "Jessica", "Amelia", "Lucy", "Grace", "Chloe", "Hannah", "Ella", "Lukas", "Sofia",
         "Pierre", "Marie", "Javier", "Lucia", "Sven", "Anna", "Marco", "Giulia"]
LAST = ["Smith", "Jones", "Taylor", "Brown", "Williams", "Wilson", "Johnson", "Davies", "Robinson", "Wright",
        "Thompson", "Evans", "Walker", "White", "Roberts", "Green", "Hall", "Wood", "Jackson", "Clarke", "Muller",
        "Dubois", "Garcia", "Rossi", "Jansen", "Murphy", "Kelly", "Andersen", "Silva", "Novak"]


def download_raw() -> None:
    """Fetch the UCI zip once and cache both Excel sheets as one gzip CSV."""
    import urllib.request

    RAW_CSV.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(SOURCE_URL, timeout=300) as r:  # noqa: S310 (fixed https URL)
        payload = r.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".xlsx"))
        sheets = pd.read_excel(io.BytesIO(z.read(name)), sheet_name=None, dtype={"Invoice": str, "StockCode": str})
    pd.concat(sheets.values(), ignore_index=True).to_csv(RAW_CSV, index=False, compression="gzip")


def line_type(code: str) -> str:
    if code in POSTAGE:
        return "postage"
    if code in FEES:
        return "fee"
    if code in MANUAL:
        return "manual"
    if code in DISCOUNT:
        return "discount"
    if code in OTHER_EXACT or code.startswith("GIFT_0001") or code.startswith("TEST"):
        return "other"
    return "product"


def product_family(desc: str) -> str:
    d = f" {desc.upper()} "
    for fam, keys in FAMILIES:
        if any(k in d for k in keys):
            return fam
    return "Other"


def market(country: str) -> str:
    if country == "United Kingdom":
        return "United Kingdom"
    return "Europe" if country in EUROPE else "Rest of World"


def load_raw() -> pd.DataFrame:
    if not RAW_CSV.exists():
        download_raw()
    return pd.read_csv(RAW_CSV, dtype={"Invoice": str, "StockCode": str, "Description": str, "Customer ID": str,
                                       "Country": str}, parse_dates=["InvoiceDate"])


def prepare(df: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict]:
    rep: dict = {"source_rows": int(len(df)), "source_columns": list(df.columns)}
    rep["profile"] = {
        "missing_description": int(df.Description.isna().sum()),
        "missing_customer_id": int(df["Customer ID"].isna().sum()),
        "missing_customer_id_pct": round(float(df["Customer ID"].isna().mean() * 100), 2),
        "exact_duplicate_rows": int(df.duplicated().sum()),
        "negative_quantity_rows": int((df.Quantity < 0).sum()),
        "zero_price_rows": int((df.Price == 0).sum()),
        "negative_price_rows": int((df.Price < 0).sum()),
        "date_min": str(df.InvoiceDate.min()), "date_max": str(df.InvoiceDate.max()),
        "countries": int(df.Country.nunique()), "invoices": int(df.Invoice.nunique()), "stock_codes": int(df.StockCode.nunique()),
    }
    rules: dict[str, int] = {}

    d = df.rename(columns={"Invoice": "invoice_no", "StockCode": "stock_code", "Description": "description",
                           "Quantity": "quantity", "InvoiceDate": "invoice_ts", "Price": "unit_price",
                           "Customer ID": "customer_id", "Country": "country"}).copy()
    # R1 trim text, normalise ids: customer ids were exported as floats ("13085.0")
    for c in ("invoice_no", "stock_code", "description", "country"):
        d[c] = d[c].str.strip()
    d["stock_code"] = d.stock_code.str.upper()
    d["customer_id"] = d.customer_id.str.replace(r"\.0$", "", regex=True)
    # R2 exact duplicate lines (same invoice, product, qty, price, timestamp, customer) are double scans
    n = len(d); d = d.drop_duplicates(); rules["R2_exact_duplicates_removed"] = n - len(d)
    # R3 invoice type from the invoice prefix: C = cancellation, A = bad-debt adjustment
    d["invoice_type"] = np.select([d.invoice_no.str.startswith("C"), d.invoice_no.str.startswith("A")],
                                  ["cancellation", "adjustment"], "sale")
    # R4 zero-price lines are stock write-offs ("damaged", "lost", "found"), not sales -> excluded
    zero = d.unit_price == 0
    rules["R4_zero_price_lines_removed"] = int(zero.sum()); d = d[~zero]
    # R5 sale invoices with negative quantity that survive R4 are stock corrections -> excluded
    bad = (d.invoice_type == "sale") & (d.quantity <= 0)
    rules["R5_negative_qty_on_sale_invoice_removed"] = int(bad.sum()); d = d[~bad]
    # R6 line type from stock code (postage, fees, manual, discount, other, product)
    d["line_type"] = d.stock_code.map(line_type)
    rules["R6_non_product_lines_flagged"] = int((d.line_type != "product").sum())
    # R7 one canonical description per stock code (most frequent among priced lines)
    canon = (d.dropna(subset=["description"]).groupby(["stock_code", "description"]).size()
             .reset_index(name="n").sort_values(["stock_code", "n"], ascending=[True, False])
             .drop_duplicates("stock_code").set_index("stock_code").description)
    rules["R7_missing_description_filled"] = int(d.description.isna().sum())
    rules["R7_description_variants_unified"] = int((d.description.notna() & (d.description != d.stock_code.map(canon))).sum())
    d["description"] = d.stock_code.map(canon).fillna("UNKNOWN")
    # R8 market from country; 'Unspecified' stays as country, market Rest of World
    d["market"] = d.country.map(market)
    # R9 missing customer id = guest checkout; kept for revenue, excluded from customer analytics
    rules["R9_guest_lines_kept_without_customer"] = int(d.customer_id.isna().sum())

    d = d.sort_values(["invoice_ts", "invoice_no"], kind="stable").reset_index(drop=True)
    d["line_id"] = np.arange(1, len(d) + 1)
    d["invoice_date"] = d.invoice_ts.dt.date
    d["line_amount"] = (d.quantity * d.unit_price).round(2)

    # products + SIMULATED cost ratio (dataset has no costs; deterministic, seed 42, U(0.45, 0.75))
    codes = sorted(d.stock_code.unique())
    ratio = pd.Series(np.random.default_rng(42).uniform(0.45, 0.75, len(codes)).round(4), index=codes)
    products = pd.DataFrame({"stock_code": codes})
    products["description"] = products.stock_code.map(canon).fillna("UNKNOWN")
    products["is_product"] = products.stock_code.map(line_type).eq("product")
    products["product_family"] = np.where(products.is_product, products.description.map(product_family), "Non-product")
    products["est_cost_ratio"] = products.stock_code.map(ratio)
    d["est_unit_cost"] = (d.unit_price * d.stock_code.map(ratio)).round(4)

    # customers: modal country, first invoice date
    reg = d.dropna(subset=["customer_id"])
    country = reg.groupby(["customer_id", "country"]).size().reset_index(name="n") \
        .sort_values(["customer_id", "n"], ascending=[True, False]).drop_duplicates("customer_id").set_index("customer_id").country
    customers = reg.groupby("customer_id").invoice_date.min().rename("first_invoice_date").reset_index()
    customers.insert(1, "country", customers.customer_id.map(country))
    rng = np.random.default_rng(7)
    f, l_ = rng.choice(FIRST, len(customers)), rng.choice(LAST, len(customers))
    contacts = pd.DataFrame({
        "customer_id": customers.customer_id,
        "full_name": [f"{a} {b}" for a, b in zip(f, l_)],
        "email": [f"{a.lower()}.{b.lower()}{cid}@example.com" for a, b, cid in zip(f, l_, customers.customer_id)],
        "phone": [f"+44 7{rng.integers(100, 999)} {rng.integers(100000, 999999)}" for _ in range(len(customers))],
    })

    # calendar: UK bank holidays + observed trading closures (no invoices for 3+ consecutive weekdays)
    days = pd.Series(1, index=pd.to_datetime(sorted(d.invoice_date.unique())))
    full = pd.date_range(days.index.min(), days.index.max(), freq="D")
    closed = full.difference(days.index)
    gaps, start = [], None
    for i, day in enumerate(closed):
        if start is None:
            start = day
        nxt = closed[i + 1] if i + 1 < len(closed) else None
        if nxt is None or (nxt - day).days > 1:
            if (day - start).days >= 3:
                gaps.append((start.date().isoformat(), day.date().isoformat()))
            start = None
    events = [(s, e, n, "uk_bank_holiday", "UK public holiday: wholesale customers and the warehouse do not trade.")
              for s, e, n in UK_HOLIDAYS]
    for s, e in gaps:
        xmas = s[5:7] in ("12", "01")
        events.append((s, e, "Christmas trading closure" if xmas else "Easter trading closure", "closure",
                       "No invoices recorded: annual Christmas / New Year shutdown." if xmas
                       else "No invoices recorded over the Easter bank-holiday weekend."))
    for y in (2010, 2011):
        events.append((f"{y}-09-01", f"{y}-11-30", "Christmas wholesale peak", "season",
                       "Retailers stock up for Christmas: September-November is the busiest period of the year."))
    events.append(("2011-12-09", "2011-12-09", "Dataset ends (partial day)", "data",
                   "Last invoice 2011-12-09 12:50; treat this day as incomplete."))
    calendar = pd.DataFrame(events, columns=["start_date", "end_date", "event_name", "event_type", "description"]) \
        .sort_values("start_date").reset_index(drop=True)

    lines = d[["line_id", "invoice_no", "invoice_type", "invoice_ts", "invoice_date", "customer_id", "country", "market",
               "stock_code", "line_type", "quantity", "unit_price", "line_amount", "est_unit_cost"]]
    sales = lines[(lines.invoice_type == "sale") & (lines.line_type == "product")]
    canc = lines[(lines.invoice_type == "cancellation") & (lines.line_type == "product")]
    fam_rev = sales.merge(products[["stock_code", "product_family"]], on="stock_code").groupby("product_family").line_amount.sum()
    rep["rules"] = rules
    rep["output"] = {
        "invoice_lines": int(len(lines)), "product_sale_lines": int(len(sales)), "cancellation_lines": int(len(canc)),
        "products": int(len(products)), "customers": int(len(customers)), "calendar_events": int(len(calendar)),
        "date_min": str(lines.invoice_date.min()), "date_max": str(lines.invoice_date.max()),
        "product_revenue_gbp": round(float(sales.line_amount.sum()), 2),
        "cancelled_value_gbp": round(float(-canc.line_amount.sum()), 2),
        "product_family_revenue_share": (fam_rev / fam_rev.sum()).round(4).sort_values(ascending=False).to_dict(),
        "trading_closures_detected": gaps,
    }
    tables = {"products": products, "customers": customers, "customer_contacts": contacts,
              "invoice_lines": lines, "calendar_events": calendar}
    return tables, rep


def main() -> None:
    tables, rep = prepare(load_raw())
    OUT.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(OUT / f"{name}.csv.gz", index=False, compression="gzip")
    (OUT / "data_quality_report.json").write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
    print(json.dumps(rep, indent=2, default=str))


if __name__ == "__main__":
    main()
