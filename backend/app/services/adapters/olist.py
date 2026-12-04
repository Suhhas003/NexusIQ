"""Olist Brazilian E-Commerce (Kaggle, CC BY-NC-SA 4.0) -> NexusIQ O2C templates.

Real orders, items, shipments and payments of a Brazilian marketplace, 2016-2018, in BRL.

Mapping
* customers    <- customer_unique_id (one person can have several per-order customer_id values); region = state.
* products     <- product_id; name = English category + short id; unit_price = median item price.
                  unit_cost is NOT in the source: price x (1 - assumed margin), recorded as an assumption.
* sales_orders <- order_items grouped by (order, product): quantity = item count, unit_price = mean item price.
                  Freight charged to the customer becomes a line of the service SKU ``FREIGHT`` with quantity = the
                  freight amount and unit price 1.00, so invoice, shipment value and payments can reconcile.
* fulfilments  <- order_delivered_carrier_date (handed to the carrier), all lines of the order.
* invoices     <- one AR invoice per order = items + freight, dated at payment approval; due the same day
                  (marketplace orders are paid up front).
* payments     <- order_payments rows, direction IN, dated at payment approval (the source has no settlement date).
* event_log    <- purchase, payment approval, carrier hand-over and customer delivery timestamps per order.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.services.adapters.common import Conversion, SourceInfo, assumed_cost, money, qty

INFO = SourceInfo(
    name="olist",
    title="Brazilian E-Commerce Public Dataset by Olist",
    publisher="Olist (via Kaggle)",
    url="https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
    licence="CC BY-NC-SA 4.0",
    citation="Olist, Brazilian E-Commerce Public Dataset by Olist, Kaggle, 2018.",
    currency="BRL",
    timezone="America/Sao_Paulo",
)

FILES = {
    "orders": "olist_orders_dataset.csv", "items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv", "products": "olist_products_dataset.csv",
    "customers": "olist_customers_dataset.csv", "categories": "product_category_name_translation.csv",
}
EXCLUDED_STATUSES = {"canceled", "unavailable"}
FREIGHT_SKU = "FREIGHT"


def load(src: Path) -> dict[str, pd.DataFrame]:
    return {k: pd.read_csv(src / f, dtype=str, encoding="utf-8-sig") for k, f in FILES.items()}


def sources(src: Path) -> list[Path]:
    return [src / f for f in FILES.values()]


def _ts(v) -> str | None:
    return None if pd.isna(v) or v == "" else str(v).strip().replace(" ", "T")


def _day(v) -> str | None:
    return None if pd.isna(v) or v == "" else str(v)[:10]


def convert(frames: dict[str, pd.DataFrame], *, start: str | None = None, end: str | None = None,
            assumed_margin: float = 0.30, events: bool = True) -> Conversion:
    conv = Conversion("olist", options={"start": start, "end": end, "assumed_margin": assumed_margin,
                                        "events": events})
    conv.assumptions = [
        f"Product unit cost is not in the source; it is set to unit price x (1 - {assumed_margin}) (assumed gross "
        "margin). Margins, COGS and inventory values derived from it are assumptions, not observations.",
        "Freight charged to the customer is a sales-order line of the service SKU FREIGHT (quantity = freight in BRL, "
        "unit price 1.00, cost 1.00: a pass-through with no margin).",
        "Invoices are dated at payment approval and due the same day (marketplace orders are prepaid).",
        "Payments are dated at payment approval; the source has no settlement date.",
        "Shipment date = hand-over to the carrier (order_delivered_carrier_date).",
        "Timestamps are local Brazil time without offset; create the organization with timezone America/Sao_Paulo.",
    ]
    orders = frames["orders"].copy()
    conv.stats["source_orders"] = len(orders)
    excluded = orders["order_status"].isin(EXCLUDED_STATUSES)
    for status, n in orders.loc[excluded, "order_status"].value_counts().items():
        conv.drop(f"order_status_{status}", n)
    orders = orders[~excluded]
    day = orders["order_purchase_timestamp"].str[:10]
    if start:
        conv.drop("order_before_start", int((day < start).sum()))
        orders = orders[day >= start]
        day = day[day >= start]
    if end:
        conv.drop("order_on_or_after_end", int((day >= end).sum()))
        orders = orders[day < end]
    keep = set(orders["order_id"])

    items = frames["items"][frames["items"]["order_id"].isin(keep)].copy()
    items["price"] = items["price"].astype(float)
    items["freight_value"] = items["freight_value"].astype(float)
    no_items = keep - set(items["order_id"])
    conv.drop("order_without_items", len(no_items))
    orders = orders[~orders["order_id"].isin(no_items)]
    keep -= no_items

    # Customers: map per-order customer_id to the stable customer_unique_id.
    cust = frames["customers"].set_index("customer_id")
    orders = orders.join(cust[["customer_unique_id", "customer_state"]], on="customer_id")
    customers = (orders.drop_duplicates("customer_unique_id")
                 .sort_values("customer_unique_id"))
    conv.add("customers", ["customer_code", "name", "segment", "region", "payment_terms_days"], [
        {"customer_code": c, "name": f"Customer {c[:8]}", "region": s, "payment_terms_days": 0}
        for c, s in zip(customers["customer_unique_id"], customers["customer_state"], strict=True)])

    # Products.
    cats = dict(zip(frames["categories"]["product_category_name"], frames["categories"]["product_category_name_english"],
                    strict=True))
    pcat = frames["products"].set_index("product_id")["product_category_name"]
    med = items.groupby("product_id")["price"].median().sort_index()
    prod_rows = []
    for pid, price in med.items():
        raw = pcat.get(pid)
        cat = cats.get(raw, raw) if isinstance(raw, str) else None
        prod_rows.append({"sku": pid, "name": f"{cat or 'uncategorised'} {pid[:8]}", "category": cat,
                          "unit_cost": assumed_cost(price, assumed_margin), "unit_price": money(price), "uom": "unit"})
    has_freight = bool((items["freight_value"] > 0).any())
    if has_freight:
        prod_rows.append({"sku": FREIGHT_SKU, "name": "Freight charged to customer", "category": "service",
                          "unit_cost": "1.00", "unit_price": "1.00", "uom": "BRL"})
    conv.add("products", ["sku", "name", "category", "unit_cost", "unit_price", "uom"], prod_rows)

    # Sales orders.
    o = orders.set_index("order_id")
    lines = (items.groupby(["order_id", "product_id"], sort=True)
             .agg(quantity=("price", "size"), unit_price=("price", "mean")).reset_index())
    freight = items.groupby("order_id")["freight_value"].sum()
    so_rows, ship_rows = [], []
    for r in lines.itertuples(index=False):
        h = o.loc[r.order_id]
        so_rows.append({"so_number": r.order_id, "customer_code": h["customer_unique_id"], "sku": r.product_id,
                        "quantity": qty(r.quantity), "unit_price": money(r.unit_price, "0.0001"), "discount_pct": None,
                        "order_date": _day(h["order_purchase_timestamp"]),
                        "promised_date": _day(h["order_estimated_delivery_date"]), "currency": "BRL"})
    for oid, fv in freight.items():
        if fv > 0:
            h = o.loc[oid]
            so_rows.append({"so_number": oid, "customer_code": h["customer_unique_id"], "sku": FREIGHT_SKU,
                            "quantity": qty(round(fv, 2)), "unit_price": "1.0000", "discount_pct": None,
                            "order_date": _day(h["order_purchase_timestamp"]),
                            "promised_date": _day(h["order_estimated_delivery_date"]), "currency": "BRL"})
    so_rows.sort(key=lambda r: (r["so_number"], r["sku"]))
    conv.add("sales_orders", ["so_number", "customer_code", "sku", "quantity", "unit_price", "discount_pct",
                              "order_date", "promised_date", "currency"], so_rows)
    conv.stats["sales_orders"] = len(keep)
    conv.stats["sales_order_lines"] = len(so_rows)

    for r in so_rows:
        shipped = o.loc[r["so_number"], "order_delivered_carrier_date"]
        if _ts(shipped):
            ship_rows.append({"shipment_number": f"SHP-{r['so_number']}", "so_number": r["so_number"], "sku": r["sku"],
                              "fulfilled_qty": r["quantity"], "shipped_at": _ts(shipped), "warehouse": None})
    conv.add("fulfilments", ["shipment_number", "so_number", "sku", "fulfilled_qty", "shipped_at", "warehouse"],
             ship_rows)
    conv.stats["orders_not_handed_to_carrier"] = len(keep) - len({r["so_number"] for r in ship_rows})

    # Invoices and payments.
    goods = items.groupby("order_id")["price"].sum()
    inv_rows, pay_rows = [], []
    pays = frames["payments"][frames["payments"]["order_id"].isin(keep)].copy()
    pays["payment_value"] = pays["payment_value"].astype(float)
    for oid in sorted(keep):
        h = o.loc[oid]
        when = _day(h["order_approved_at"]) or _day(h["order_purchase_timestamp"])
        inv_rows.append({"invoice_number": f"INV-{oid}", "invoice_type": "AR", "counterparty_code": h["customer_unique_id"],
                         "reference_number": oid, "invoice_date": when, "due_date": when,
                         "amount": money(goods[oid] + freight.get(oid, 0.0)), "currency": "BRL"})
    conv.stats["orders_without_approval_date"] = int(o["order_approved_at"].isna().sum())
    for r in pays.sort_values(["order_id", "payment_sequential"]).itertuples(index=False):
        if r.payment_value <= 0:
            conv.drop("payment_zero_value")
            continue
        h = o.loc[r.order_id]
        pay_rows.append({"payment_number": f"PAY-{r.order_id}-{r.payment_sequential}",
                         "invoice_number": f"INV-{r.order_id}",
                         "payment_date": _day(h["order_approved_at"]) or _day(h["order_purchase_timestamp"]),
                         "amount": money(r.payment_value), "direction": "IN", "currency": "BRL"})
    conv.add("invoices", ["invoice_number", "invoice_type", "counterparty_code", "reference_number", "invoice_date",
                          "due_date", "amount", "currency"], inv_rows)
    conv.add("payments", ["payment_number", "invoice_number", "payment_date", "amount", "direction", "currency"],
             pay_rows)

    if events:
        steps = [("order_purchase_timestamp", "Order placed"), ("order_approved_at", "Payment approved"),
                 ("order_delivered_carrier_date", "Handed to carrier"),
                 ("order_delivered_customer_date", "Delivered to customer")]
        ev = []
        for oid in sorted(keep):
            h = o.loc[oid]
            for col, act in steps:
                t = _ts(h[col])
                if t:
                    ev.append({"case_id": oid, "activity": act, "timestamp": t, "event_id": f"{oid}:{act}",
                               "process": "O2C", "resource": None, "object_type": "sales_order", "object_id": oid})
        conv.add("event_log", ["case_id", "activity", "timestamp", "event_id", "process", "resource", "object_type",
                               "object_id"], ev)
    return conv
