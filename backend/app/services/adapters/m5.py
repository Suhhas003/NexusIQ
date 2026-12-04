"""M5 Forecasting (Walmart, via Kaggle) -> NexusIQ products and daily aggregate sales orders.

Real daily unit sales of 3,049 Walmart products in 10 US stores, 2011-01-29 to 2016-05-22, with weekly selling prices
(USD) and a calendar of events and SNAP days. The source holds daily totals per product and store, not orders.

Mapping (one store per organization)
* customers    <- one walk-in customer per store, ``STORE-<store_id>`` (the source has no customer data).
* products     <- item_id; unit_price = median weekly selling price in the window. unit_cost is NOT in the source:
                  price x (1 - assumed margin), recorded as an assumption.
* sales_orders <- one daily aggregate order per store and day, ``<store>-<date>``, with one line per item sold that
                  day: quantity = units sold, unit_price = that week's selling price. Days with zero sales emit no
                  line; days without a price (item not yet on sale) are dropped and counted.
* extras/calendar.csv  <- events and SNAP flags for the window (reference for C3; not a template).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.services.adapters.common import Conversion, SourceInfo, assumed_cost, money, qty

INFO = SourceInfo(
    name="m5",
    title="M5 Forecasting - Accuracy (Walmart)",
    publisher="University of Nicosia / Walmart (via Kaggle)",
    url="https://www.kaggle.com/competitions/m5-forecasting-accuracy",
    licence="Kaggle competition data; use under the competition rules (research and education)",
    citation="Makridakis, S., Spiliotis, E., Assimakopoulos, V. (2022). M5 accuracy competition: Results, findings, "
             "and conclusions. International Journal of Forecasting 38(4).",
    currency="USD",
    timezone="America/Los_Angeles",
)
FILES = {"sales": "sales_train_evaluation.csv", "prices": "sell_prices.csv", "calendar": "calendar.csv"}


def sources(src: Path) -> list[Path]:
    return [src / f for f in FILES.values()]


def load(src: Path, store: str, dept: str | None) -> dict[str, pd.DataFrame]:
    sales = pd.read_csv(src / FILES["sales"])
    sales = sales[sales["store_id"] == store]
    if dept:
        sales = sales[sales["dept_id"] == dept]
    prices = pd.read_csv(src / FILES["prices"])
    prices = prices[(prices["store_id"] == store) & prices["item_id"].isin(sales["item_id"])]
    return {"sales": sales, "prices": prices, "calendar": pd.read_csv(src / FILES["calendar"])}


def convert(frames: dict[str, pd.DataFrame], *, store: str = "CA_1", dept: str | None = "FOODS_3",
            start: str | None = "2015-05-23", end: str | None = None, max_items: int | None = None,
            assumed_margin: float = 0.25) -> Conversion:
    conv = Conversion("m5", options={"store": store, "dept": dept, "start": start, "end": end,
                                     "max_items": max_items, "assumed_margin": assumed_margin})
    conv.assumptions = [
        f"Product unit cost is not in the source; it is set to unit price x (1 - {assumed_margin}) (assumed gross "
        "margin). Margins and COGS derived from it are assumptions, not observations.",
        "Each store-day is one aggregate sales order for a walk-in customer; the source has daily totals, not orders.",
        "Only one store is converted per run (one organization per store); the default window is the last 365 days.",
        "The source has no stock, shipment, receivable or payment data; none are emitted.",
    ]
    sales = frames["sales"]
    sales = sales[sales["store_id"] == store]
    if dept:
        sales = sales[sales["dept_id"] == dept]
    sales = sales.sort_values("item_id")
    if max_items:
        sales = sales.head(max_items)
    cal = frames["calendar"].set_index("d")
    days = [c for c in sales.columns if c.startswith("d_") and c in cal.index]
    if start:
        days = [c for c in days if cal.at[c, "date"] >= start]
    if end:
        days = [c for c in days if cal.at[c, "date"] < end]
    long = sales.melt(id_vars=["item_id"], value_vars=days, var_name="d", value_name="units")
    conv.stats["item_days"] = len(long)
    zero = long["units"] <= 0
    conv.stats["zero_sale_item_days"] = int(zero.sum())
    long = long[~zero]
    long["date"] = long["d"].map(cal["date"])
    long["wm_yr_wk"] = long["d"].map(cal["wm_yr_wk"])
    pr = frames["prices"]
    pr = pr[pr["store_id"] == store][["item_id", "wm_yr_wk", "sell_price"]]
    long = long.merge(pr, on=["item_id", "wm_yr_wk"], how="left")
    conv.drop("sale_without_price", int(long["sell_price"].isna().sum()))
    long = long.dropna(subset=["sell_price"]).sort_values(["date", "item_id"])

    cust = f"STORE-{store}"
    conv.add("customers", ["customer_code", "name", "segment", "region", "payment_terms_days"],
             [{"customer_code": cust, "name": f"Walk-in customers, store {store}", "segment": "retail store",
               "region": store.split("_")[0], "payment_terms_days": 0}])
    conv.add("sales_orders", ["so_number", "customer_code", "sku", "quantity", "unit_price", "discount_pct",
                              "order_date", "promised_date", "currency"],
             [{"so_number": f"{store}-{r.date}", "customer_code": cust, "sku": r.item_id, "quantity": qty(r.units),
               "unit_price": money(r.sell_price, "0.0001"), "discount_pct": None, "order_date": r.date,
               "promised_date": None, "currency": "USD"} for r in long.itertuples(index=False)])
    window = set(long["wm_yr_wk"])
    med = pr[pr["wm_yr_wk"].isin(window)].groupby("item_id")["sell_price"].median()
    items = sales[["item_id", "dept_id", "cat_id"]].drop_duplicates("item_id")
    conv.add("products", ["sku", "name", "category", "unit_cost", "unit_price", "uom"], [
        {"sku": r.item_id, "name": r.item_id.replace("_", " ").title(), "category": r.dept_id,
         "unit_cost": assumed_cost(med[r.item_id], assumed_margin), "unit_price": money(med[r.item_id]), "uom": "unit"}
        for r in items.itertuples(index=False) if r.item_id in med.index])
    conv.drop("item_without_price_in_window", int((~items["item_id"].isin(med.index)).sum()))

    c = cal[cal["date"].isin(set(long["date"]))].reset_index()
    snap = f"snap_{store.split('_')[0]}"
    conv.extras["calendar"] = (["date", "weekday", "event_name_1", "event_type_1", "event_name_2", "event_type_2",
                                "snap"], [
        {"date": r["date"], "weekday": r["weekday"], "event_name_1": _s(r["event_name_1"]),
         "event_type_1": _s(r["event_type_1"]), "event_name_2": _s(r["event_name_2"]),
         "event_type_2": _s(r["event_type_2"]), "snap": int(r[snap]) if snap in r else None}
        for _, r in c.sort_values("date").iterrows()])
    conv.stats.update({"products": len(med), "sales_orders": long["date"].nunique(), "sales_order_lines": len(long),
                       "first_day": long["date"].min() if len(long) else None,
                       "last_day": long["date"].max() if len(long) else None})
    return conv


def _s(v):
    return None if pd.isna(v) else v
