"""UCI Online Retail II (CC BY 4.0) -> NexusIQ customers, products and sales orders.

Real transactions of a UK online gift wholesaler/retailer, 2009-12-01 to 2011-12-09, in GBP. Each source line is one
product on one invoice. The source records sales only: there are no shipments, receivables or payments, so the adapter
emits no fulfilments, invoices or payments. Its main use is real demand and price history for C2 and C3.

Mapping
* sales_orders <- lines with a positive quantity and price, grouped by (Invoice, StockCode): quantity summed,
                  unit_price = quantity-weighted mean. order_date = invoice date.
* customers    <- Customer ID (name is anonymised in the source, so it is "Customer <id>"); region = Country.
                  Lines without a Customer ID go to one customer ``GUEST`` instead of being dropped, so demand
                  history stays complete.
* products     <- StockCode with the most frequent description; unit_price = median selling price.
                  unit_cost is NOT in the source: price x (1 - assumed margin), recorded as an assumption.

Dropped and counted: cancellations (Invoice starting with "C"), non-positive quantity or price, and non-merchandise
codes (postage, fees, manual adjustments: StockCode not starting with a digit).
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from app.services.adapters.common import Conversion, SourceInfo, assumed_cost, money, qty

INFO = SourceInfo(
    name="online_retail_ii",
    title="Online Retail II",
    publisher="UCI Machine Learning Repository (D. Chen)",
    url="https://archive.ics.uci.edu/dataset/502/online+retail+ii",
    licence="CC BY 4.0",
    citation="Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. "
             "https://doi.org/10.24432/C5CG6D",
    currency="GBP",
    timezone="Europe/London",
)
FILE = "online_retail_II.xlsx"
MERCH = re.compile(r"^\d")
GUEST = "GUEST"


def sources(src: Path) -> list[Path]:
    return [src / FILE]


def load(src: Path) -> pd.DataFrame:
    sheets = pd.read_excel(src / FILE, sheet_name=None, dtype={"Invoice": str, "StockCode": str})
    return pd.concat(sheets.values(), ignore_index=True)


def convert(df: pd.DataFrame, *, start: str | None = None, end: str | None = None,
            assumed_margin: float = 0.30) -> Conversion:
    conv = Conversion("online_retail_ii", options={"start": start, "end": end, "assumed_margin": assumed_margin})
    conv.assumptions = [
        f"Product unit cost is not in the source; it is set to unit price x (1 - {assumed_margin}) (assumed gross "
        "margin). Margins and COGS derived from it are assumptions, not observations.",
        "Lines without a Customer ID are assigned to one customer GUEST so that demand history stays complete.",
        "Returns and cancellations are excluded, so demand is gross sales, not net of returns.",
        "The source has no shipment, receivable or payment data; no fulfilments, invoices or payments are emitted.",
    ]
    d = df.copy()
    d["Invoice"] = d["Invoice"].astype(str).str.strip()
    d["StockCode"] = d["StockCode"].astype(str).str.strip().str.upper()
    d["InvoiceDate"] = pd.to_datetime(d["InvoiceDate"])
    d["day"] = d["InvoiceDate"].dt.strftime("%Y-%m-%d")
    conv.stats["source_lines"] = len(d)

    def drop(mask: pd.Series, reason: str) -> None:
        nonlocal d
        conv.drop(reason, int(mask.sum()))
        d = d[~mask]

    drop(d["Invoice"].str.startswith("C"), "cancellation_or_return")
    if start:
        drop(d["day"] < start, "before_start")
    if end:
        drop(d["day"] >= end, "on_or_after_end")
    drop(~d["StockCode"].str.match(MERCH), "non_merchandise_code")
    drop(d["Quantity"] <= 0, "non_positive_quantity")
    drop(d["Price"] <= 0, "non_positive_price")

    d["customer_code"] = d["Customer ID"].map(lambda v: GUEST if pd.isna(v) else f"C{int(v)}")
    conv.stats["guest_lines"] = int((d["customer_code"] == GUEST).sum())

    # An invoice has one customer and one date in the source; keep the first if a line disagrees.
    head = d.sort_values(["Invoice", "InvoiceDate"]).groupby("Invoice").agg(customer=("customer_code", "first"),
                                                                             day=("day", "first"))
    d["amount"] = d["Quantity"] * d["Price"]
    lines = d.groupby(["Invoice", "StockCode"], sort=True).agg(q=("Quantity", "sum"), a=("amount", "sum")).reset_index()
    so_rows = [{"so_number": r.Invoice, "customer_code": head.at[r.Invoice, "customer"], "sku": r.StockCode,
                "quantity": qty(r.q), "unit_price": money(r.a / r.q, "0.0001"), "discount_pct": None,
                "order_date": head.at[r.Invoice, "day"], "promised_date": None, "currency": "GBP"}
               for r in lines.itertuples(index=False)]
    conv.add("sales_orders", ["so_number", "customer_code", "sku", "quantity", "unit_price", "discount_pct",
                              "order_date", "promised_date", "currency"], so_rows)

    country = d.groupby("customer_code")["Country"].agg(lambda s: s.mode().iat[0] if not s.mode().empty else None)
    conv.add("customers", ["customer_code", "name", "segment", "region", "payment_terms_days"], [
        {"customer_code": c, "name": "Guest checkout (no customer id in source)" if c == GUEST else f"Customer {c[1:]}",
         "segment": "guest" if c == GUEST else None, "region": country.get(c)} for c in sorted(country.index)])

    desc = d.dropna(subset=["Description"]).groupby("StockCode")["Description"].agg(lambda s: s.mode().iat[0])
    price = d.groupby("StockCode")["Price"].median()
    conv.add("products", ["sku", "name", "category", "unit_cost", "unit_price", "uom"], [
        {"sku": s, "name": str(desc.get(s, s)).strip()[:200] or s, "category": None,
         "unit_cost": assumed_cost(p, assumed_margin), "unit_price": money(p), "uom": "unit"}
        for s, p in price.sort_index().items()])

    conv.stats.update({"sales_orders": int(head.shape[0]), "sales_order_lines": len(so_rows),
                       "customers": len(country), "products": len(price),
                       "first_day": d["day"].min() if len(d) else None, "last_day": d["day"].max() if len(d) else None})
    return conv
