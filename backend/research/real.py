"""Access to the public datasets for the real-data experiments (E7-E10).

The data lives in the git-ignored ``data/converted/`` (see docs/DATASETS.md). When a folder is missing the experiment
reports itself as skipped instead of failing, so the suite still runs on machines without the downloads (CI).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from research.common import ROOT

CONVERTED = ROOT / "data" / "converted"

LABEL_DEMAND = "REAL_DEMAND_AND_PRICES__ASSUMED_COSTS_AND_CASH"
LABEL_REAL = "REAL_DATA"
LABEL_REAL_PANEL = "REAL_DATA__NO_GROUND_TRUTH"


def folder(name: str) -> Path | None:
    f = CONVERTED / name
    return f if (f / "manifest.json").exists() else None


def manifest(f: Path) -> dict:
    return json.loads((f / "manifest.json").read_text(encoding="utf-8"))


def read(f: Path, kind: str) -> pd.DataFrame:
    files = sorted(f.glob(f"*_{kind}*.csv"))
    return pd.concat([pd.read_csv(x, dtype=str, keep_default_na=False) for x in files], ignore_index=True)


def completed_series(f: Path) -> dict:
    """Real daily demand and realised prices of the selected products, plus the assumed costs and suppliers."""
    m = manifest(f)
    start, end = date.fromisoformat(m["window"]["start"]), date.fromisoformat(m["window"]["end"])
    days = (end - start).days
    skus = m["products"]
    so = read(f, "sales_orders")
    so["t"] = (pd.to_datetime(so["order_date"]) - pd.Timestamp(start)).dt.days
    so["q"] = so["quantity"].astype(float)
    so["v"] = so["q"] * so["unit_price"].astype(float) * (1 - pd.to_numeric(so["discount_pct"], errors="coerce")
                                                           .fillna(0.0))
    demand = {s: np.zeros(days) for s in skus}
    value = {s: np.zeros(days) for s in skus}
    for s, t, q, v in zip(so["sku"], so["t"], so["q"], so["v"], strict=True):
        demand[s][t] += q
        value[s][t] += v
    prods = read(f, "products").set_index("sku")
    sups = read(f, "suppliers").set_index("supplier_code")
    po = read(f, "purchase_orders")
    sup_of = po.groupby("sku")["supplier_code"].first().to_dict()
    return {"manifest": m, "start": start, "days": days, "skus": skus, "demand": demand, "value": value,
            "list_price": prods["unit_price"].astype(float).to_dict(), "cost": prods["unit_cost"].astype(float)
            .to_dict(), "name": prods["name"].to_dict(), "supplier": sup_of,
            "lead": {k: int(v) for k, v in sups["lead_time_days"].items()},
            "terms": {k: int(v) for k, v in sups["payment_terms_days"].items()}}


def day(start: date, t: int) -> date:
    return start + timedelta(days=t)
