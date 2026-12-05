"""Fill the gaps of a converted retail dataset so the whole NexusIQ pipeline can run on its real sales.

The public retail datasets (Online Retail II, M5) hold real sales orders, real prices and real customers, but no
suppliers, purchase orders, receipts, stock counts, invoices, payments or cash. Without these the planner, the
reconciliation engine and the decision workflow have nothing to work on. This module **reconstructs** the missing
side of the business from the real sales, under named assumptions, and keeps the two apart:

* **Real** (``is_synthetic = false``): the products, customers and sales-order lines of the selected products, as
  converted from the source. Unit cost is the adapter's assumed margin (docs/DATASETS.md).
* **Reconstructed** (``is_synthetic = true``): everything else. It is what a business with these real sales would
  have recorded if it replenished and invoiced by the stated rules:

  - suppliers: products are spread over ``n_suppliers`` suppliers, with assumed lead times and payment terms;
  - purchase orders and goods receipts: a weekly order-up-to policy on the trailing 28-day mean of the *real*
    demand. When stock would not cover a real order, an expedited same-day purchase is recorded instead, because
    the real business did ship the order. Expedites are counted in the manifest;
  - shipments: each real order line ships in full ``ship_lag`` days after the order;
  - invoices and payments: a supplier invoice per receipt, paid on its due date; a customer invoice per order, paid
    on its due date (assumed customer terms);
  - opening stock (the order-up-to level), opening cash and the minimum cash reserve (in days of purchase cost);
  - closing stock and cash: exact roll-forwards of the above, so C1 reconciles them;
  - an event log of the reconstructed P2P and O2C steps.

Because the reconstructed files are flagged synthetic, every plan, outcome and report built on them carries the
SYNTHETIC label. Results show how NexusIQ behaves on real demand and prices; the financial side is an assumption.

Run from ``backend/``::

    python -m app.services.adapters complete online_retail_ii --start 2011-03-01 --end 2011-12-01 --top 40
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from app.services.adapters.common import money, qty, to_csv_parts

COLUMNS = {
    "suppliers": ["supplier_code", "name", "lead_time_days", "payment_terms_days", "capacity_per_week", "currency"],
    "customers": ["customer_code", "name", "segment", "region", "payment_terms_days"],
    "products": ["sku", "name", "category", "unit_cost", "unit_price", "uom", "substitute_sku", "complement_sku"],
    "purchase_orders": ["po_number", "supplier_code", "sku", "ordered_qty", "unit_cost", "order_date",
                        "promised_date", "currency"],
    "goods_receipts": ["receipt_number", "po_number", "sku", "received_qty", "received_at", "warehouse"],
    "sales_orders": ["so_number", "customer_code", "sku", "quantity", "unit_price", "discount_pct", "order_date",
                     "promised_date", "currency"],
    "fulfilments": ["shipment_number", "so_number", "sku", "fulfilled_qty", "shipped_at", "warehouse"],
    "invoices": ["invoice_number", "invoice_type", "counterparty_code", "reference_number", "invoice_date",
                 "due_date", "amount", "currency"],
    "payments": ["payment_number", "invoice_number", "payment_date", "amount", "direction", "currency"],
    "inventory_snapshot": ["sku", "warehouse", "on_hand_qty", "as_of"],
    "cash_balance": ["as_of", "amount", "min_cash_reserve", "currency"],
    "event_log": ["case_id", "activity", "timestamp", "event_id", "process", "resource", "object_type", "object_id",
                  "sku", "quantity", "amount"],
}
REAL = ("customers", "products", "sales_orders")
ORDER = ["suppliers", "customers", "products", "cash_balance", "inventory_snapshot", "purchase_orders",
         "goods_receipts", "sales_orders", "fulfilments", "invoices", "payments", "event_log"]
WALK_IN = re.compile(r"^(GUEST|STORE-)")


@dataclass
class Assumptions:
    n_suppliers: int = 4
    lead_days: tuple[int, ...] = (7, 10, 14, 21)
    terms_days: tuple[int, ...] = (30, 30, 45, 60)
    review_days: int = 7
    safety_days: int = 7
    safety_z: float = 1.65  # plus z x daily std x sqrt(lead + review): about 95 % cycle service
    rate_window_days: int = 28
    ship_lag_days: int = 0
    customer_terms_days: int = 30  # account customers; walk-in / guest customers pay on the day
    opening_cash_days: float = 30.0  # opening cash = days of average purchase cost (raised if needed, see below)
    reserve_days: float = 10.0  # minimum cash reserve = days of average purchase cost

    def describe(self) -> list[str]:
        return [
            f"Suppliers: products spread over {self.n_suppliers} reconstructed suppliers by revenue rank; lead times "
            f"{list(self.lead_days)} days and payment terms {list(self.terms_days)} days (assumed).",
            f"Purchasing: review every {self.review_days} days, order up to (lead + review + {self.safety_days} "
            f"days) x the trailing {self.rate_window_days}-day mean of real demand, plus {self.safety_z:g} x its daily"
            " standard deviation x sqrt(lead + review) (assumed policy, about 95 % cycle service).",
            "Stockouts: the real business shipped every real order, so a shortfall is covered by an expedited "
            "same-day purchase (counted in the manifest).",
            f"Shipments: every real order line ships in full {self.ship_lag_days} day(s) after the order (assumed).",
            f"Customer payment: account customers pay {self.customer_terms_days} days after the invoice; guest and "
            "walk-in customers on the day (assumed).",
            "Supplier payment: each receipt is invoiced on the day and paid on its due date (assumed).",
            f"Cash: opening cash {self.opening_cash_days:g} days of average purchase cost, raised if needed so that "
            f"trade flows alone never take cash below the reserve of {self.reserve_days:g} days (assumed). Operating "
            "expenses, wages, rent and tax are not modelled.",
            "Opening stock: each product's order-up-to level at the start (assumed).",
            "Unmodelled: returns, damaged stock, supplier short deliveries, partial shipments and discounts.",
        ]


@dataclass
class Result:
    rows: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    stats: Counter = field(default_factory=Counter)
    derived: dict = field(default_factory=dict)


def _read(src: Path, kind: str, prefix: str) -> pd.DataFrame:
    files = sorted(src.glob(f"{prefix}_{kind}*.csv"))
    if not files:
        raise FileNotFoundError(f"No {kind} file in {src}: run the dataset adapter first")
    return pd.concat([pd.read_csv(f, dtype=str, keep_default_na=False) for f in files], ignore_index=True)


def _ts(d: date, hour: int) -> str:
    return f"{d.isoformat()}T{hour:02d}:00:00"


def _stem(name: str) -> str:
    """Product family from the name: drop colour/pattern words, keep the leading two words (Online Retail names
    look like 'JUMBO BAG RED RETROSPOT')."""
    words = re.findall(r"[A-Z]+", name.upper())
    return " ".join(words[:2]) if len(words) >= 3 else ""


def _links(products: pd.DataFrame, lines: pd.DataFrame) -> tuple[dict, dict, dict]:
    """Derived links between the selected products, from the real data only.

    * complement: the product bought in the same order most often relative to chance (lift >= 1.5, >= 20 orders);
      not computed when every order holds every product (aggregate store-day orders, as in M5).
    * substitute: another product of the same name family with the closest price.
    """
    comp, subs = {}, {}
    orders = lines.groupby("so_number")["sku"].apply(frozenset)
    n = len(orders)
    multi_basket = lines["customer_code"].nunique() > 1
    note = {"complement": "co-purchase lift within the selected products" if multi_basket else
            "not derived: orders are aggregate store-days", "substitute": "same name family, closest price"}
    if multi_basket and n:
        cnt, pair = Counter(), Counter()
        for skus in orders:
            for a in skus:
                cnt[a] += 1
                for b in skus:
                    if a != b:
                        pair[(a, b)] += 1
        for a in cnt:
            best = max(((pair[(a, b)] * n / (cnt[a] * cnt[b]), b) for b in cnt if b != a and pair[(a, b)] >= 20),
                       default=None)
            if best and best[0] >= 1.5:
                comp[a] = best[1]
    fam = defaultdict(list)
    price = dict(zip(products["sku"], products["unit_price"].astype(float), strict=True))
    for sku, name in zip(products["sku"], products["name"], strict=True):
        if s := _stem(name):
            fam[s].append(sku)
    for skus in fam.values():
        for a in skus:
            others = [b for b in skus if b != a]
            if others:
                subs[a] = min(others, key=lambda b: (abs(price[b] - price[a]), b))
    return comp, subs, note


def complete(src: Path, out: Path, *, start: date, end: date, top: int = 40,
             a: Assumptions | None = None) -> dict:
    """Write real + reconstructed template CSVs for the ``top`` products by revenue in [start, end) to ``out``."""
    a = a or Assumptions()
    man_src = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    prefix = man_src["dataset"]
    currency = man_src["organization_currency"]
    products = _read(src, "products", prefix)
    customers = _read(src, "customers", prefix)
    so = _read(src, "sales_orders", prefix)
    so["d"] = pd.to_datetime(so["order_date"]).dt.date
    so = so[(so["d"] >= start) & (so["d"] < end)].copy()
    so["q"] = so["quantity"].astype(float)
    so["p"] = so["unit_price"].astype(float)
    so["disc"] = pd.to_numeric(so["discount_pct"], errors="coerce").fillna(0.0)
    so["rev"] = so["q"] * so["p"] * (1 - so["disc"])
    rev = so.groupby("sku")["rev"].sum().sort_values(ascending=False)
    skus = [s for s in rev.index if s in set(products["sku"])][:top]
    if not skus:
        raise ValueError("No sales in the window")
    so = so[so["sku"].isin(skus)].sort_values(["d", "so_number", "sku"]).reset_index(drop=True)
    prods = products[products["sku"].isin(skus)].set_index("sku").loc[skus].reset_index()
    cost = dict(zip(prods["sku"], prods["unit_cost"].astype(float), strict=True))
    r = Result()

    # ---- real files (products gain derived links)
    comp, subs, link_note = _links(prods, so)
    for _, p in prods.iterrows():
        r.rows["products"].append({**{c: p.get(c, "") for c in COLUMNS["products"]},
                                   "substitute_sku": subs.get(p["sku"], ""), "complement_sku": comp.get(p["sku"], "")})
    cust_used = set(so["customer_code"])
    terms_of = {}
    for _, c in customers[customers["customer_code"].isin(cust_used)].iterrows():
        walk = bool(WALK_IN.match(c["customer_code"]))
        terms_of[c["customer_code"]] = 0 if walk else a.customer_terms_days
        r.rows["customers"].append({k: c.get(k, "") for k in COLUMNS["customers"]})  # as in the source
    for _, ln in so.iterrows():
        r.rows["sales_orders"].append({k: ln[k] for k in COLUMNS["sales_orders"]})

    # ---- suppliers (by revenue rank, round robin)
    sup_of, sup = {}, {}
    for i in range(a.n_suppliers):
        code = f"RS-{i + 1:02d}"
        sup[code] = (a.lead_days[i % len(a.lead_days)], a.terms_days[i % len(a.terms_days)])
        r.rows["suppliers"].append({"supplier_code": code, "name": f"Reconstructed supplier {i + 1}",
                                    "lead_time_days": str(sup[code][0]), "payment_terms_days": str(sup[code][1]),
                                    "capacity_per_week": "", "currency": currency})
    for i, s in enumerate(skus):
        sup_of[s] = f"RS-{i % a.n_suppliers + 1:02d}"

    # ---- replenishment on real daily demand
    days = (end - start).days
    demand = {s: [0.0] * days for s in skus}
    for s, d, q in zip(so["sku"], so["d"], so["q"], strict=True):
        demand[s][(d - start).days] += q
    first_rate = {s: max(sum(demand[s][:a.rate_window_days]) / a.rate_window_days, 0.0) for s in skus}
    opening = {}
    receipts: dict[int, list] = defaultdict(list)  # day -> [(po, sku, qty)]
    po_lines: dict[tuple[int, str], list] = defaultdict(list)  # (day, supplier) -> [(sku, qty, lead)]
    stock = {}
    for s in skus:
        lead = sup[sup_of[s]][0]
        h0 = demand[s][:a.rate_window_days]
        sd0 = (sum((x - first_rate[s]) ** 2 for x in h0) / len(h0)) ** 0.5
        opening[s] = math.ceil(first_rate[s] * (lead + a.review_days + a.safety_days)
                               + a.safety_z * sd0 * math.sqrt(lead + a.review_days))
        stock[s] = float(opening[s])
    on_order = {s: [] for s in skus}  # [(arrival day, qty)]
    for t in range(days):
        for s in skus:
            arrived = [x for x in on_order[s] if x[0] == t]
            stock[s] += sum(q for _, q in arrived)
            on_order[s] = [x for x in on_order[s] if x[0] != t]
        for s in skus:
            if stock[s] < demand[s][t]:  # the real order shipped: an expedited purchase covered the gap
                gap = math.ceil(demand[s][t] - stock[s])
                po_lines[(t, sup_of[s])].append((s, gap, 0))
                receipts[t].append((sup_of[s], s, gap, t))
                stock[s] += gap
                r.stats["expedited_lines"] += 1
                r.stats["expedited_units"] += gap
            stock[s] -= demand[s][t]
        if t % a.review_days == 0:
            for s in skus:
                lead = sup[sup_of[s]][0]
                lo = max(0, t - a.rate_window_days)
                hist = demand[s][lo:t] if t > lo else demand[s][:a.rate_window_days]
                rate = sum(hist) / len(hist)
                sd = (sum((x - rate) ** 2 for x in hist) / len(hist)) ** 0.5
                target = rate * (lead + a.review_days + a.safety_days) +                     a.safety_z * sd * math.sqrt(lead + a.review_days)
                pos = stock[s] + sum(q for _, q in on_order[s])
                if pos < target:
                    q = math.ceil(target - pos)
                    on_order[s].append((t + lead, q))
                    po_lines[(t, sup_of[s])].append((s, q, lead))
                    if t + lead < days:
                        receipts[t + lead].append((sup_of[s], s, q, t))
    closing = {s: stock[s] for s in skus}

    # ---- P2P documents: POs, receipts, AP invoices, payments
    po_no: dict[tuple[int, str, int], str] = {}
    flows: dict[int, float] = defaultdict(float)  # cash by day (index may be >= days: after the window)
    events = r.rows["event_log"]
    n = 0
    for (t, code), lines in sorted(po_lines.items()):
        for lead in sorted({ln[2] for ln in lines}):
            n += 1
            po = f"RPO-{n:05d}"
            po_no[(t, code, lead)] = po
            d = start + timedelta(days=t)
            for s, q, _ in [ln for ln in lines if ln[2] == lead]:
                r.rows["purchase_orders"].append({
                    "po_number": po, "supplier_code": code, "sku": s, "ordered_qty": qty(q),
                    "unit_cost": money(cost[s]), "order_date": d.isoformat(),
                    "promised_date": (d + timedelta(days=lead)).isoformat(), "currency": currency})
            events.append(_ev("P2P", po, "Create Purchase Order", _ts(d, 9), "buyer", "purchase_order", po))
    gr = inv = pay = 0
    for t in sorted(receipts):
        d = start + timedelta(days=t)
        by_po: dict[str, list] = defaultdict(list)
        same_day = set()
        for code, s, q, t0 in receipts[t]:
            lead = t - t0
            by_po[po_no[(t0, code, lead)]].append((code, s, q))
            if lead == 0:
                same_day.add(po_no[(t0, code, lead)])
        for po, lines in by_po.items():
            hour = 14 if po in same_day else 8  # an expedited receipt arrives after its 09:00 order
            gr += 1
            grn = f"RGR-{gr:05d}"
            for _, s, q in lines:
                r.rows["goods_receipts"].append({"receipt_number": grn, "po_number": po, "sku": s,
                                                 "received_qty": qty(q), "received_at": _ts(d, hour),
                                                 "warehouse": "MAIN"})
            events.append(_ev("P2P", po, "Record Goods Receipt", _ts(d, hour), "warehouse", "goods_receipt", grn))
            code = lines[0][0]
            amount = sum(q * cost[s] for _, s, q in lines)
            inv += 1
            inv_no = f"RAP-{inv:05d}"
            due = d + timedelta(days=sup[code][1])
            r.rows["invoices"].append({"invoice_number": inv_no, "invoice_type": "AP", "counterparty_code": code,
                                       "reference_number": po, "invoice_date": d.isoformat(),
                                       "due_date": due.isoformat(), "amount": money(amount), "currency": currency})
            events.append(_ev("P2P", po, "Receive Supplier Invoice", _ts(d, 16), "accounts", "invoice", inv_no))
            if due < end:
                pay += 1
                r.rows["payments"].append({"payment_number": f"RPY-{pay:05d}", "invoice_number": inv_no,
                                           "payment_date": due.isoformat(), "amount": money(amount),
                                           "direction": "OUT", "currency": currency})
                events.append(_ev("P2P", po, "Pay Supplier Invoice", _ts(due, 12), "accounts", "payment",
                                  f"RPY-{pay:05d}"))
                flows[(due - start).days] -= float(money(amount))

    # ---- O2C documents for the real orders: shipments, AR invoices, collections
    sh = 0
    for so_no, g in so.groupby("so_number", sort=False):
        d = g["d"].iloc[0]
        ship = min(d + timedelta(days=a.ship_lag_days), end - timedelta(days=1))
        sh += 1
        shp = f"RSH-{sh:06d}"
        cust = g["customer_code"].iloc[0]
        events.append(_ev("O2C", so_no, "Create Sales Order", _ts(d, 10), "sales", "sales_order", so_no))
        for _, ln in g.iterrows():
            r.rows["fulfilments"].append({"shipment_number": shp, "so_number": so_no, "sku": ln["sku"],
                                          "fulfilled_qty": ln["quantity"], "shipped_at": _ts(ship, 15),
                                          "warehouse": "MAIN"})
        events.append(_ev("O2C", so_no, "Ship Goods", _ts(ship, 15), "warehouse", "fulfilment", shp))
        amount = float(sum(float(money(x)) for x in g["rev"]))
        inv += 1
        inv_no = f"RAR-{inv:06d}"
        due = ship + timedelta(days=terms_of.get(cust, a.customer_terms_days))
        r.rows["invoices"].append({"invoice_number": inv_no, "invoice_type": "AR", "counterparty_code": cust,
                                   "reference_number": so_no, "invoice_date": ship.isoformat(),
                                   "due_date": due.isoformat(), "amount": money(amount), "currency": currency})
        events.append(_ev("O2C", so_no, "Issue Sales Invoice", _ts(ship, 18), "accounts", "invoice", inv_no))
        if due < end:
            pay += 1
            r.rows["payments"].append({"payment_number": f"RPY-{pay:05d}", "invoice_number": inv_no,
                                       "payment_date": due.isoformat(), "amount": money(amount), "direction": "IN",
                                       "currency": currency})
            events.append(_ev("O2C", so_no, "Receive Customer Payment", _ts(due, 19 if due == ship else 11),
                              "accounts", "payment",
                              f"RPY-{pay:05d}"))
            flows[(due - start).days] += float(money(amount))

    # ---- stock and cash positions (exact roll-forwards)
    for s in skus:
        r.rows["inventory_snapshot"].append({"sku": s, "warehouse": "MAIN", "on_hand_qty": qty(opening[s]),
                                             "as_of": start.isoformat()})
        r.rows["inventory_snapshot"].append({"sku": s, "warehouse": "MAIN", "on_hand_qty": qty(closing[s]),
                                             "as_of": end.isoformat()})
    daily_cost = sum(float(x["ordered_qty"]) * float(x["unit_cost"]) for x in r.rows["purchase_orders"]) / days
    reserve = round(a.reserve_days * daily_cost, 2)
    cash0 = round(a.opening_cash_days * daily_cost, 2)
    bal, low = cash0, cash0
    for t in range(days):
        bal += flows.get(t, 0.0)
        low = min(low, bal)
    raised = 0.0
    if low < reserve:
        raised = round(reserve - low, 2)
        cash0 = round(cash0 + raised, 2)
    cash_end = round(cash0 + sum(v for t, v in flows.items() if t < days), 2)
    for d, amt in ((start, cash0), (end, cash_end)):
        r.rows["cash_balance"].append({"as_of": d.isoformat(), "amount": money(amt),
                                       "min_cash_reserve": money(reserve), "currency": currency})

    # ---- write
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.csv"):
        old.unlink()
    files = []
    for kind in ORDER:
        rows = r.rows.get(kind, [])
        if not rows:
            continue
        parts = to_csv_parts(rows, COLUMNS[kind])
        for i, payload in enumerate(parts):
            name = f"{prefix}_{kind}{f'_part{i + 1:02d}' if len(parts) > 1 else ''}.csv"
            (out / name).write_bytes(payload)
            files.append({"file": name, "kind": kind, "synthetic": kind not in REAL,
                          "rows": len(rows) if len(parts) == 1 else None})
    manifest = {
        "dataset": prefix, "title": man_src.get("title"), "licence": man_src.get("licence"),
        "citation": man_src.get("citation"), "completed_from": src.name,
        "source_options": man_src.get("options"), "source_assumptions": man_src.get("assumptions"),
        "organization_currency": currency, "organization_timezone": man_src.get("organization_timezone"),
        "window": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
        "products": skus, "top_by_revenue": top,
        "real_kinds": list(REAL), "reconstructed_kinds": [k for k in ORDER if k not in REAL and r.rows.get(k)],
        "assumptions": asdict(a), "assumption_text": a.describe(),
        "derived_links": {"complement": comp, "substitute": subs, "method": link_note},
        "reconstruction": {
            "expedited_unit_share": round(r.stats["expedited_units"] / max(1.0, sum(sum(v) for v in demand.values())), 4),
            "opening_cash": cash0, "opening_cash_raised_by": raised, "closing_cash": cash_end,
            "min_cash_reserve": reserve, "average_daily_purchase_cost": round(daily_cost, 2),
            "expedited_lines": r.stats["expedited_lines"], "expedited_units": r.stats["expedited_units"],
            "purchase_order_lines": len(r.rows["purchase_orders"]),
            "real_order_lines": len(r.rows["sales_orders"]),
            "open_payables_at_end": sum(1 for x in r.rows["invoices"] if x["invoice_type"] == "AP"
                                        and date.fromisoformat(x["due_date"]) >= end),
            "open_receivables_at_end": sum(1 for x in r.rows["invoices"] if x["invoice_type"] == "AR"
                                           and date.fromisoformat(x["due_date"]) >= end),
        },
        "row_counts": {k: len(v) for k, v in r.rows.items()},
        "upload_order": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    return manifest


def _ev(process, case, activity, ts, resource, obj_type, obj_id) -> dict:
    return {"case_id": case, "activity": activity, "timestamp": ts, "event_id": f"{case}:{activity}:{obj_id}",
            "process": process, "resource": resource, "object_type": obj_type, "object_id": obj_id,
            "sku": "", "quantity": "", "amount": ""}
