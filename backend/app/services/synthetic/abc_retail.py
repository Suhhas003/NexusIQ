"""Synthetic ABC Retail: a fictional SME grocery wholesaler ([DOC] §5.2). ALL DATA IS SYNTHETIC.

A seeded day-by-day simulation (2026-09-01 .. 2026-11-29) produces consistent P2P and O2C records:
  * customer orders -> shipments (limited by stock) -> AR invoices -> collections (some late, some open)
  * reorder-point replenishment -> POs -> receipts after supplier lead time (some partial) -> AP invoices -> payments
  * opening/closing inventory and cash, where closing = opening + inflows - outflows exactly
  * an event log for both processes

Demand has a known structure that later phases use as ground truth: a promotion on SKU-A (rice) raises A's
demand, lowers its substitute SKU-B and raises its complement SKU-C. Parameters are returned in the manifest.

Known injected issues (also in the manifest) let the platform demonstrate exception handling:
  * supplier SUP-03 has no lead time / payment terms (evidence gap for the replenishment decision)
  * one goods receipt references a PO that does not exist (unmatched reference)
  * one payment row is duplicated (duplicate key -> rejected row)
  * one AP invoice is billed above the received value (price variance for three-way match in Phase 3)
"""

import csv
import io
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

START = date(2026, 9, 1)
DAYS = 90
END = START + timedelta(days=DAYS - 1)  # 2026-11-29, last business day simulated
SNAPSHOT = END + timedelta(days=1)  # closing snapshot date 2026-11-30
OPENING_CASH = Decimal("1500000.00")
MIN_CASH = Decimal("500000.00")
CENT = Decimal("0.01")

PRODUCTS = [
    # sku, name, category, cost, price, base daily demand, supplier
    ("SKU-A", "Basmati Rice 5kg", "Rice", "520.00", "720.00", 14, "SUP-01"),
    ("SKU-B", "Sona Masoori Rice 5kg", "Rice", "380.00", "480.00", 16, "SUP-01"),
    ("SKU-C", "Dal Tadka Mix 500g", "Ready Mix", "60.00", "95.00", 10, "SUP-03"),
    ("SKU-D", "Sunflower Oil 1L", "Edible Oil", "130.00", "165.00", 22, "SUP-02"),
    ("SKU-E", "Groundnut Oil 1L", "Edible Oil", "175.00", "220.00", 12, "SUP-02"),
    ("SKU-F", "Whole Wheat Atta 10kg", "Flour", "340.00", "430.00", 11, "SUP-01"),
    ("SKU-G", "Sugar 5kg", "Staples", "210.00", "250.00", 15, "SUP-03"),
    ("SKU-H", "Assam Tea 500g", "Beverages", "190.00", "275.00", 8, "SUP-02"),
]
SUBSTITUTE = {"SKU-A": "SKU-B", "SKU-D": "SKU-E"}
COMPLEMENT = {"SKU-A": "SKU-C"}

SUPPLIERS = [
    # code, name, true lead time, true terms, weekly capacity, lead/terms disclosed?
    ("SUP-01", "Annapurna Grains Pvt Ltd", 7, 30, 2500, True),
    ("SUP-02", "Sunrise Oils & Beverages", 10, 45, 1800, True),
    ("SUP-03", "Metro Staples Traders", 14, 30, 1500, False),
]

# Promotion: 10% off SKU-A in these weeks (week index from START).
PROMO_WEEKS = {2, 3, 7, 8}
PROMO_DISCOUNT = Decimal("0.10")
CAUSAL = {"own_effect_pct": 0.45, "substitute_effect_pct": -0.25, "complement_effect_pct": 0.30}

RESOURCES_P2P = ["purchasing.ravi", "stores.meena", "accounts.arjun"]
RESOURCES_O2C = ["sales.priya", "warehouse.kiran", "accounts.arjun"]


@dataclass
class World:
    rng: random.Random
    stock: dict[str, int] = field(default_factory=dict)
    on_order: dict[str, int] = field(default_factory=dict)
    rows: dict[str, list[dict]] = field(default_factory=lambda: {k: [] for k in (
        "suppliers", "customers", "products", "purchase_orders", "goods_receipts", "sales_orders", "fulfilments",
        "invoices", "payments", "inventory_snapshot", "cash_balance", "event_log")})
    pending_receipts: list[tuple[date, str, str, int, str]] = field(default_factory=list)  # day, po, sku, qty, sup
    pending_ap: list[tuple[date, dict]] = field(default_factory=list)
    pending_ar: list[tuple[date, dict]] = field(default_factory=list)
    cash_in: Decimal = Decimal("0")
    cash_out: Decimal = Decimal("0")
    po_seq: int = 0
    so_seq: int = 0
    grn_seq: int = 0
    shp_seq: int = 0
    inv_seq: int = 0
    pay_seq: int = 0
    stockout_units: dict[str, int] = field(default_factory=dict)


def _money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_EVEN)


def _ts(d: date, hour: int, minute: int = 0) -> str:
    # Local business time without offset: interpreted in the organization's timezone on import.
    return datetime(d.year, d.month, d.day, hour, minute).isoformat()


_ACTIVITY_CODE = {
    "Create Purchase Order": "CPO", "Record Goods Receipt": "GR", "Receive Supplier Invoice": "APINV",
    "Pay Supplier Invoice": "APPAY", "Create Sales Order": "CSO", "Ship Goods": "SHIP",
    "Issue Sales Invoice": "ARINV", "Receive Customer Payment": "ARPAY",
}


def _event(w: World, process: str, case: str, activity: str, ts: str, resource: str, obj_type: str, obj_id: str,
           sku: str = "", qty="", amount="") -> None:
    # Stable id from the activity and the business object (not the time), so regenerated data upserts cleanly.
    event_id = f"{_ACTIVITY_CODE[activity]}:{obj_id}"
    w.rows["event_log"].append({"event_id": event_id, "case_id": case, "activity": activity, "timestamp": ts,
                                "process": process,
                                "resource": resource, "object_type": obj_type, "object_id": obj_id, "sku": sku,
                                "quantity": str(qty), "amount": str(amount)})


def _poisson(rng: random.Random, lam: float) -> int:
    # Knuth; fine for small lambda
    l, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= l:
            return k
        k += 1


def generate(seed: int = 42) -> tuple[list[tuple[str, str, bytes]], dict]:
    rng = random.Random(seed)
    w = World(rng)
    prod = {p[0]: p for p in PRODUCTS}
    sup = {s[0]: s for s in SUPPLIERS}
    customers = [(f"CUST-{i:03d}", n, seg, reg, terms) for i, (n, seg, reg, terms) in enumerate([
        ("Shree Ganesh Kirana", "retail", "Pune", 15), ("Patil Provision Store", "retail", "Pune", 15),
        ("FreshMart Supermarket", "wholesale", "Mumbai", 30), ("Daily Needs Mart", "retail", "Nashik", 15),
        ("Hotel Sai Palace", "horeca", "Pune", 30), ("Om Sai Traders", "wholesale", "Satara", 30),
        ("City Super Bazaar", "wholesale", "Mumbai", 30), ("Laxmi General Stores", "retail", "Pune", 15),
        ("Green Leaf Restaurant", "horeca", "Mumbai", 30), ("Apna Bazaar", "retail", "Nashik", 15),
        ("Royal Caterers", "horeca", "Pune", 30), ("Balaji Wholesale", "wholesale", "Kolhapur", 45),
    ], start=1)]
    slow_payers = {"CUST-006", "CUST-012"}

    for code, name, lead, terms, cap, disclosed in SUPPLIERS:
        w.rows["suppliers"].append({"supplier_code": code, "name": name,
                                    "lead_time_days": str(lead) if disclosed else "",
                                    "payment_terms_days": str(terms) if disclosed else "",
                                    "capacity_per_week": str(cap) if disclosed else "", "currency": "INR"})
    for code, name, seg, reg, terms in customers:
        w.rows["customers"].append({"customer_code": code, "name": name, "segment": seg, "region": reg,
                                    "payment_terms_days": str(terms)})
    for sku, name, cat, cost, price, _, _ in PRODUCTS:
        w.rows["products"].append({"sku": sku, "name": name, "category": cat, "unit_cost": cost, "unit_price": price,
                                   "uom": "pack", "substitute_sku": SUBSTITUTE.get(sku, ""),
                                   "complement_sku": COMPLEMENT.get(sku, "")})

    # Opening stock ~ 12 days of demand.
    for sku, *_rest in PRODUCTS:
        base = prod[sku][5]
        w.stock[sku] = base * 12
        w.on_order[sku] = 0
        w.rows["inventory_snapshot"].append({"sku": sku, "warehouse": "MAIN", "on_hand_qty": str(w.stock[sku]),
                                             "as_of": START.isoformat()})
    opening_stock = dict(w.stock)
    w.rows["cash_balance"].append({"as_of": START.isoformat(), "amount": str(OPENING_CASH),
                                   "min_cash_reserve": str(MIN_CASH), "currency": "INR"})

    receipts_by_sku: dict[str, int] = {s: 0 for s in prod}
    shipped_by_sku: dict[str, int] = {s: 0 for s in prod}
    variance_injected = False
    variance_invoice: str | None = None

    for day_idx in range(DAYS):
        d = START + timedelta(days=day_idx)
        week = day_idx // 7
        promo = week in PROMO_WEEKS

        # 1) goods receipts due today
        due = [r for r in w.pending_receipts if r[0] == d]
        w.pending_receipts = [r for r in w.pending_receipts if r[0] != d]
        for _, po, sku, qty, supc in due:
            w.grn_seq += 1
            grn = f"GRN-{w.grn_seq:05d}"
            w.stock[sku] += qty
            w.on_order[sku] -= qty
            receipts_by_sku[sku] += qty
            ts = _ts(d, 10 + rng.randint(0, 5), rng.choice([0, 15, 30, 45]))
            w.rows["goods_receipts"].append({"receipt_number": grn, "po_number": po, "sku": sku,
                                             "received_qty": str(qty), "received_at": ts, "warehouse": "MAIN"})
            _event(w, "P2P", po, "Record Goods Receipt", ts, RESOURCES_P2P[1], "goods_receipt", grn, sku, qty)
            # AP invoice for the received value, dated the same day
            w.inv_seq += 1
            inv = f"AP-{w.inv_seq:05d}"
            value = _money(Decimal(prod[sku][3]) * qty)
            if not variance_injected and day_idx > 30 and sku == "SKU-F":
                value = _money(value * Decimal("1.06"))  # injected price variance
                variance_injected = True
                variance_invoice = inv
            terms = sup[supc][3]
            row = {"invoice_number": inv, "invoice_type": "AP", "counterparty_code": supc, "reference_number": po,
                   "invoice_date": d.isoformat(), "due_date": (d + timedelta(days=terms)).isoformat(),
                   "amount": str(value), "currency": "INR"}
            w.rows["invoices"].append(row)
            _event(w, "P2P", po, "Receive Supplier Invoice", _ts(d, 16), RESOURCES_P2P[2], "invoice", inv,
                   amount=value)
            w.pending_ap.append((d + timedelta(days=terms), row))

        # 2) customer orders, shipped same/next day subject to stock
        n_orders = _poisson(rng, 4.0)
        for _ in range(n_orders):
            w.so_seq += 1
            so = f"SO-{w.so_seq:05d}"
            cust = rng.choice(customers)
            lines = rng.sample([p[0] for p in PRODUCTS], k=rng.randint(1, 3))
            if promo and "SKU-A" not in lines and rng.random() < 0.5:
                lines.append("SKU-A")
            order_hour = 9 + rng.randint(0, 7)
            ts_order = _ts(d, order_hour, rng.choice([0, 10, 20, 30, 40, 50]))
            _event(w, "O2C", so, "Create Sales Order", ts_order, RESOURCES_O2C[0], "sales_order", so)
            ship_day = d + timedelta(days=rng.choice([0, 1, 1, 2]))
            shipped_lines = []
            for sku in lines:
                base = prod[sku][5] / 4.0  # per-order mean quantity
                mult = 1.0
                if promo:
                    mult *= 1 + {"SKU-A": CAUSAL["own_effect_pct"], "SKU-B": CAUSAL["substitute_effect_pct"],
                                 "SKU-C": CAUSAL["complement_effect_pct"]}.get(sku, 0.0)
                mult *= 1.15 if d.weekday() in (4, 5) else 1.0  # Fri/Sat uplift
                qty = max(1, _poisson(rng, base * mult))
                disc = PROMO_DISCOUNT if (promo and sku == "SKU-A") else Decimal("0")
                w.rows["sales_orders"].append({"so_number": so, "customer_code": cust[0], "sku": sku,
                                               "quantity": str(qty), "unit_price": prod[sku][4],
                                               "discount_pct": str(disc), "order_date": d.isoformat(),
                                               "promised_date": (d + timedelta(days=2)).isoformat(),
                                               "currency": "INR"})
                if ship_day > END:
                    continue
                ship = min(qty, w.stock[sku])
                if ship < qty:
                    w.stockout_units[sku] = w.stockout_units.get(sku, 0) + (qty - ship)
                if ship > 0:
                    w.stock[sku] -= ship
                    shipped_by_sku[sku] += ship
                    shipped_lines.append((sku, ship, Decimal(prod[sku][4]) * (1 - disc)))
            if shipped_lines:
                w.shp_seq += 1
                shp = f"SHP-{w.shp_seq:05d}"
                ship_hour = 14 + rng.randint(0, 3)
                if ship_day == d and ship_hour <= order_hour:  # same-day shipment always follows the order
                    ship_hour = order_hour + 1
                ts_ship = _ts(ship_day, ship_hour)
                total = Decimal("0")
                for sku, ship, net_price in shipped_lines:
                    w.rows["fulfilments"].append({"shipment_number": shp, "so_number": so, "sku": sku,
                                                  "fulfilled_qty": str(ship), "shipped_at": ts_ship,
                                                  "warehouse": "MAIN"})
                    total += net_price * ship
                _event(w, "O2C", so, "Ship Goods", ts_ship, RESOURCES_O2C[1], "fulfilment", shp)
                w.inv_seq += 1
                inv = f"AR-{w.inv_seq:05d}"
                total = _money(total)
                row = {"invoice_number": inv, "invoice_type": "AR", "counterparty_code": cust[0],
                       "reference_number": so, "invoice_date": ship_day.isoformat(),
                       "due_date": (ship_day + timedelta(days=cust[4])).isoformat(), "amount": str(total),
                       "currency": "INR"}
                w.rows["invoices"].append(row)
                _event(w, "O2C", so, "Issue Sales Invoice", _ts(ship_day, 18), RESOURCES_O2C[2], "invoice", inv,
                       amount=total)
                delay = rng.randint(10, 35) if cust[0] in slow_payers else rng.randint(-3, 6)
                w.pending_ar.append((ship_day + timedelta(days=cust[4] + delay), row))

        # 3) replenishment: order-up-to policy when inventory position falls below reorder point
        for sku, *_ in PRODUCTS:
            supc = prod[sku][6]
            lead = sup[supc][2]
            daily = prod[sku][5]
            rop = daily * (lead + 4)
            position = w.stock[sku] + w.on_order[sku]
            if position < rop:
                qty = int(math.ceil((daily * (lead + 14) - position) / 10.0) * 10)
                w.po_seq += 1
                po = f"PO-{w.po_seq:05d}"
                w.on_order[sku] += qty
                w.rows["purchase_orders"].append({"po_number": po, "supplier_code": supc, "sku": sku,
                                                  "ordered_qty": str(qty), "unit_cost": prod[sku][3],
                                                  "order_date": d.isoformat(),
                                                  "promised_date": (d + timedelta(days=lead)).isoformat(),
                                                  "currency": "INR"})
                _event(w, "P2P", po, "Create Purchase Order", _ts(d, 17), RESOURCES_P2P[0], "purchase_order", po,
                       sku, qty)
                actual = lead + rng.choice([-1, 0, 0, 1, 2, 4])
                if rng.random() < 0.12:  # partial shipment: 80 % now, rest 3 days later
                    first = int(qty * 0.8)
                    w.pending_receipts.append((d + timedelta(days=actual), po, sku, first, supc))
                    w.pending_receipts.append((d + timedelta(days=actual + 3), po, sku, qty - first, supc))
                else:
                    w.pending_receipts.append((d + timedelta(days=actual), po, sku, qty, supc))

        # 4) cash movements due today (supplier payments on due date, collections per customer behaviour)
        for when, inv in [x for x in w.pending_ap if x[0] == d]:
            w.pay_seq += 1
            pay = f"PAY-{w.pay_seq:05d}"
            amt = Decimal(inv["amount"])
            w.rows["payments"].append({"payment_number": pay, "invoice_number": inv["invoice_number"],
                                       "payment_date": d.isoformat(), "amount": str(amt), "direction": "OUT",
                                       "currency": "INR"})
            w.cash_out += amt
            _event(w, "P2P", inv["reference_number"], "Pay Supplier Invoice", _ts(d, 12), RESOURCES_P2P[2],
                   "payment", pay, amount=amt)
        w.pending_ap = [x for x in w.pending_ap if x[0] != d]
        for when, inv in [x for x in w.pending_ar if x[0] == d]:
            w.pay_seq += 1
            pay = f"PAY-{w.pay_seq:05d}"
            amt = Decimal(inv["amount"])
            w.rows["payments"].append({"payment_number": pay, "invoice_number": inv["invoice_number"],
                                       "payment_date": d.isoformat(), "amount": str(amt), "direction": "IN",
                                       "currency": "INR"})
            w.cash_in += amt
            _event(w, "O2C", inv["reference_number"], "Receive Customer Payment", _ts(d, 11), RESOURCES_O2C[2],
                   "payment", pay, amount=amt)
        w.pending_ar = [x for x in w.pending_ar if x[0] != d]

    # Closing positions (exact roll-forward of what was generated).
    for sku, *_ in PRODUCTS:
        assert opening_stock[sku] + receipts_by_sku[sku] - shipped_by_sku[sku] == w.stock[sku]
        w.rows["inventory_snapshot"].append({"sku": sku, "warehouse": "MAIN", "on_hand_qty": str(w.stock[sku]),
                                             "as_of": SNAPSHOT.isoformat()})
    closing_cash = OPENING_CASH + w.cash_in - w.cash_out
    w.rows["cash_balance"].append({"as_of": SNAPSHOT.isoformat(), "amount": str(closing_cash),
                                   "min_cash_reserve": str(MIN_CASH), "currency": "INR"})

    # Injected data issues.
    w.rows["goods_receipts"].append({"receipt_number": "GRN-99999", "po_number": "PO-99999", "sku": "SKU-D",
                                     "received_qty": "40", "received_at": _ts(END, 11), "warehouse": "MAIN"})
    dup_payment = dict(w.rows["payments"][5])
    w.rows["payments"].append(dup_payment)

    files = [(kind, f"abc_retail_{kind}.csv", _to_csv(w.rows[kind])) for kind in (
        "suppliers", "customers", "products", "cash_balance", "inventory_snapshot", "purchase_orders",
        "goods_receipts", "sales_orders", "fulfilments", "invoices", "payments", "event_log")]
    manifest = {
        "company": "ABC Retail (fictional)",
        "synthetic": True,
        "seed": seed,
        "period": {"start": START.isoformat(), "end": END.isoformat(), "snapshot": SNAPSHOT.isoformat()},
        "currency": "INR",
        "opening_cash": str(OPENING_CASH),
        "closing_cash": str(closing_cash),
        "cash_in": str(w.cash_in),
        "cash_out": str(w.cash_out),
        "min_cash_reserve": str(MIN_CASH),
        "inventory": {s: {"opening": opening_stock[s], "receipts": receipts_by_sku[s],
                          "shipped": shipped_by_sku[s], "closing": w.stock[s]} for s in prod},
        "stockout_units": w.stockout_units,
        "promotion": {"sku": "SKU-A", "discount": str(PROMO_DISCOUNT), "weeks": sorted(PROMO_WEEKS),
                      "substitute": "SKU-B", "complement": "SKU-C", "true_effects": CAUSAL},
        "suppliers_true_parameters": {c: {"lead_time_days": l, "payment_terms_days": t, "capacity_per_week": cap,
                                          "disclosed_in_data": disc} for c, _, l, t, cap, disc in SUPPLIERS},
        "injected_issues": [
            {"type": "missing_evidence", "dataset": "suppliers", "key": "SUP-03",
             "fields": ["lead_time_days", "payment_terms_days", "capacity_per_week"]},
            {"type": "unmatched_reference", "dataset": "goods_receipts", "key": "GRN-99999", "references": "PO-99999"},
            {"type": "duplicate_key", "dataset": "payments", "key": dup_payment["payment_number"]},
            {"type": "price_variance", "dataset": "invoices", "key": variance_invoice, "variance_pct": 6.0},
        ],
        "row_counts": {k: len(v) for k, v in w.rows.items()},
    }
    return files, manifest


def _to_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")
