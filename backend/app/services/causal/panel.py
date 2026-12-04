"""Build a daily analysis panel for a price-promotion question from committed sales orders.

Unit of analysis: one calendar day (organization timezone) between the first and last sales-order date.
* Outcomes: units sold that day of the target, its substitute and its complement.
* Treatment: the target's effective price (unit price x (1 - discount), quantity-weighted over the day's lines) is at
  least ``threshold`` below its reference price (the median effective price over all days with sales). Days with no
  target sale carry the most recent known price status forward; days before the first target sale are dropped.
* Candidate adjustment variables (the user chooses):
    weekday       day-of-week indicators (weekly demand cycle);
    trend         day index (slow growth or decline);
    traffic_proxy number of sales orders that day, excluding orders that contain the target. It stands in for store
                  traffic but may itself respond to the promotion; using it is a stated assumption.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

ADJUSTMENTS = {
    "weekday": "Day-of-week indicators (weekly demand cycle)",
    "trend": "Day index (slow trend over the period)",
    "traffic_proxy": "Orders per day without the target product (traffic proxy; may respond to the promotion)",
}
DEFAULT_ADJUSTMENT = ["weekday", "trend"]


@dataclass
class Panel:
    data: pd.DataFrame
    confounders: list[str]
    roles: dict[str, str]  # role -> sku
    reference_price: float | None
    promo_price: float | None
    discount_depth: float | None
    first_day: date | None
    last_day: date | None
    dropped_days: int = 0
    notes: list[str] = field(default_factory=list)


def build(state, target: str, substitute: str | None, complement: str | None, threshold: float = 0.05,
          adjustment: list[str] | None = None) -> Panel:
    adjustment = list(adjustment or DEFAULT_ADJUSTMENT)
    roles = {"target": target, **({"substitute": substitute} if substitute else {}),
             **({"complement": complement} if complement else {})}
    so_day = {s.so_number: s.order_date for s in state.sales_orders}
    units: dict[tuple[date, str], float] = defaultdict(float)
    revenue: dict[date, float] = defaultdict(float)
    tunits: dict[date, float] = defaultdict(float)
    orders_by_day: dict[date, set] = defaultdict(set)
    target_orders: set = set()
    for ln in state.so_lines:
        d = so_day.get(ln.so_number)
        if d is None:
            continue
        orders_by_day[d].add(ln.so_number)
        if ln.sku in roles.values():
            units[(d, ln.sku)] += float(ln.quantity)
        if ln.sku == target:
            target_orders.add(ln.so_number)
            q = float(ln.quantity)
            tunits[d] += q
            revenue[d] += q * float(ln.unit_price) * (1 - float(ln.discount_pct or 0))
    if not so_day or not tunits:
        return Panel(pd.DataFrame(), [], roles, None, None, None, None, None,
                     notes=[f"No sales of {target} in the committed data."])
    days_with_price = sorted(tunits)
    eff = {d: revenue[d] / tunits[d] for d in days_with_price if tunits[d] > 0}
    ref = float(np.median(list(eff.values())))
    first, last = days_with_price[0], max(so_day.values())
    rows, status, dropped = [], None, 0
    d = min(so_day.values())
    while d <= last:
        if d in eff:
            status = int(eff[d] <= ref * (1 - threshold))
        if status is None:  # before the first target sale: price unknown
            dropped += 1
            d += timedelta(days=1)
            continue
        r = {"day": d, "promo": status, "weekday_num": d.weekday(), "trend": (d - first).days,
             "traffic_proxy": len(orders_by_day.get(d, set()) - target_orders)}
        for role, sku in roles.items():
            r[role] = units.get((d, sku), 0.0)
        rows.append(r)
        d += timedelta(days=1)
    df = pd.DataFrame(rows)
    conf: list[str] = []
    if "weekday" in adjustment:
        for k in range(1, 7):
            col = f"wd_{k}"
            df[col] = (df["weekday_num"] == k).astype(float)
            if df[col].std() > 0:
                conf.append(col)
    if "trend" in adjustment:
        df["trend"] = df["trend"].astype(float)
        conf.append("trend")
    if "traffic_proxy" in adjustment:
        df["traffic_proxy"] = df["traffic_proxy"].astype(float)
        conf.append("traffic_proxy")
    promo_prices = [eff[x] for x in eff if eff[x] <= ref * (1 - threshold)]
    pp = float(np.mean(promo_prices)) if promo_prices else None
    return Panel(df, conf, roles, ref, pp, (1 - pp / ref) if pp else None, first, last, dropped)


def candidates(state, threshold: float = 0.05, limit: int = 50) -> list[dict]:
    """Products with at least one price-cut day, most promoted days first, with their declared related products."""
    so_day = {s.so_number: s.order_date for s in state.sales_orders}
    q: dict[tuple[str, date], float] = defaultdict(float)
    rev: dict[tuple[str, date], float] = defaultdict(float)
    for ln in state.so_lines:
        d = so_day.get(ln.so_number)
        if d is None:
            continue
        x = float(ln.quantity)
        q[(ln.sku, d)] += x
        rev[(ln.sku, d)] += x * float(ln.unit_price) * (1 - float(ln.discount_pct or 0))
    by_sku: dict[str, list[float]] = defaultdict(list)
    for (sku, d), x in q.items():
        if x > 0:
            by_sku[sku].append(rev[(sku, d)] / x)
    prods = {p.sku: p for p in state.products}
    out = []
    for sku, prices in by_sku.items():
        ref = float(np.median(prices))
        n = sum(1 for p in prices if p <= ref * (1 - threshold))
        if n == 0:
            continue
        p = prods.get(sku)
        out.append({"sku": sku, "name": p.name if p else None, "sales_days": len(prices), "price_cut_days": n,
                    "substitute_sku": p.substitute_sku if p else None,
                    "complement_sku": p.complement_sku if p else None})
    out.sort(key=lambda r: (-r["price_cut_days"], r["sku"]))
    return out[:limit]
