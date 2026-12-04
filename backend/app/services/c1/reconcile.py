"""Reconciliation checks over the posted ledger and the committed records (C1).

Checks never change data; each discrepancy becomes a Finding with the evidence needed to investigate it.

* ledger_balance      every entry balances; the trial balance balances
* inventory_rollforward  opening snapshot + receipts - shipments = closing snapshot, per SKU and warehouse
* cash_rollforward    opening cash + receipts - payments = closing cash; minimum-reserve breaches
* three_way_match     PO line vs goods receipts vs supplier invoices (quantity and value)
* order_to_cash       sales order line vs shipments vs sales invoices
* payments            payment application, overpayments, overdue open items at period end
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.services.c1.ledger import Entry, Finding, Period, balances
from app.services.c1.state import ZERO, State, money

# Value tolerance for matching: the larger of 1 currency unit and 0.5 % of the expected value.
ABS_TOL = Decimal("1.00")
REL_TOL = Decimal("0.005")


def _tol(expected: Decimal) -> Decimal:
    return max(ABS_TOL, abs(expected) * REL_TOL)


def check_ledger(entries: list[Entry]) -> list[Finding]:
    out = []
    for e in entries:
        if not e.balanced:
            out.append(Finding("ledger_balance", "unbalanced_entry", "error", e.source_type, e.source_key,
                               f"Entry debits {e.total_debit} != credits {e.total_credit}",
                               amount=e.total_debit - e.total_credit))
    return out


def inventory_rollforward(s: State, period: Period) -> tuple[list[dict], list[Finding]]:
    findings: list[Finding] = []
    rows: list[dict] = []
    dates = sorted({x.as_of for x in s.inventory})
    if len(dates) < 2:
        if s.receipts or s.fulfilments:
            findings.append(Finding("inventory_rollforward", "insufficient_snapshots", "warning", "inventory", "all",
                                    "Need an opening and a closing inventory snapshot to roll stock forward; "
                                    f"found {len(dates)} snapshot date(s)"))
        return rows, findings
    snap = {(x.sku, x.warehouse, x.as_of): x.on_hand_qty for x in s.inventory}
    products = s.product_map()
    keys = sorted({(x.sku, x.warehouse) for x in s.inventory}
                  | {(r.sku, r.warehouse) for r in s.receipts} | {(f.sku, f.warehouse) for f in s.fulfilments})
    for d0, d1 in zip(dates, dates[1:]):
        rec: dict = defaultdict(lambda: ZERO)
        shp: dict = defaultdict(lambda: ZERO)
        for r in s.receipts:
            if d0 <= s.local_date(r.received_at) < d1:
                rec[(r.sku, r.warehouse)] += r.received_qty
        for f in s.fulfilments:
            if d0 <= s.local_date(f.shipped_at) < d1:
                shp[(f.sku, f.warehouse)] += f.fulfilled_qty
        for k in keys:
            opening, closing = snap.get((*k, d0)), snap.get((*k, d1))
            if opening is None and closing is None and not rec[k] and not shp[k]:
                continue
            key = f"{k[0]}@{k[1]}"
            if opening is None or closing is None:
                findings.append(Finding("inventory_rollforward", "missing_snapshot", "warning", "inventory", key,
                                        f"No {'opening' if opening is None else 'closing'} snapshot for {key} at "
                                        f"{d0 if opening is None else d1}; stock cannot be rolled forward"))
                continue
            expected = opening + rec[k] - shp[k]
            diff = closing - expected
            std = products[k[0]].unit_cost if k[0] in products else None
            row = {"sku": k[0], "warehouse": k[1], "from": d0.isoformat(), "to": d1.isoformat(),
                   "opening": str(opening), "receipts": str(rec[k]), "shipments": str(shp[k]),
                   "expected_closing": str(expected), "snapshot_closing": str(closing), "difference": str(diff),
                   "difference_value": str(money(diff * std)) if std is not None else None, "ok": diff == 0}
            rows.append(row)
            if diff != 0:
                findings.append(Finding(
                    "inventory_rollforward", "inventory_mismatch", "error", "inventory", key,
                    f"{key}: opening {opening} + receipts {rec[k]} - shipments {shp[k]} = {expected}, but the "
                    f"{d1} snapshot shows {closing} (difference {diff})",
                    amount=money(diff * std) if std is not None else None, quantity=diff,
                    details={"from": d0.isoformat(), "to": d1.isoformat()}))
    return rows, findings


def daily_cash(s: State, period: Period, opening: Decimal) -> list[dict]:
    if period.start is None or period.end is None:
        return []
    flows: dict = defaultdict(lambda: [ZERO, ZERO])
    for p in s.payments:
        flows[p.payment_date][0 if p.direction == "IN" else 1] += p.amount
    out, bal, d = [], opening, period.start
    while d < period.end:
        cin, cout = flows.get(d, [ZERO, ZERO])
        bal += cin - cout
        out.append({"date": d.isoformat(), "in": str(cin), "out": str(cout), "closing": str(money(bal))})
        d += timedelta(days=1)
    return out


def cash_rollforward(s: State, period: Period) -> tuple[list[dict], list[dict], list[Finding]]:
    findings: list[Finding] = []
    rows: list[dict] = []
    bals = sorted(s.cash, key=lambda c: c.as_of)
    if not bals:
        if s.payments:
            findings.append(Finding("cash_rollforward", "insufficient_snapshots", "warning", "cash", "all",
                                    "No cash balance snapshots; the cash position cannot be verified"))
        return rows, [], findings
    for c0, c1 in zip(bals, bals[1:]):
        cin = sum((p.amount for p in s.payments if p.direction == "IN" and c0.as_of <= p.payment_date < c1.as_of), ZERO)
        cout = sum((p.amount for p in s.payments if p.direction == "OUT" and c0.as_of <= p.payment_date < c1.as_of), ZERO)
        expected = c0.amount + cin - cout
        diff = c1.amount - expected
        rows.append({"from": c0.as_of.isoformat(), "to": c1.as_of.isoformat(), "opening": str(c0.amount),
                     "receipts": str(cin), "payments": str(cout), "expected_closing": str(money(expected)),
                     "snapshot_closing": str(c1.amount), "difference": str(money(diff)), "ok": abs(diff) < Decimal("0.01")})
        if abs(diff) >= Decimal("0.01"):
            findings.append(Finding("cash_rollforward", "cash_mismatch", "error", "cash", c1.as_of.isoformat(),
                                    f"Opening {c0.amount} + receipts {cin} - payments {cout} = {money(expected)}, "
                                    f"but the {c1.as_of} balance is {c1.amount}", amount=money(diff)))
    opening = bals[0].amount if period.start == bals[0].as_of else ZERO
    series = daily_cash(s, period, opening)
    reserve = next((c.min_cash_reserve for c in reversed(bals) if c.min_cash_reserve is not None), None)
    if reserve is not None:
        breaches = [x for x in series if Decimal(x["closing"]) < reserve]
        if breaches:
            low = min(breaches, key=lambda x: Decimal(x["closing"]))
            findings.append(Finding("cash_rollforward", "below_min_cash", "warning", "cash", low["date"],
                                    f"Cash fell below the minimum reserve {reserve} on {len(breaches)} day(s); lowest "
                                    f"{low['closing']} on {low['date']}", amount=Decimal(low["closing"]) - reserve,
                                    details={"days": [x["date"] for x in breaches], "reserve": str(reserve)}))
    return rows, series, findings


def three_way_match(s: State, period: Period) -> tuple[list[dict], list[Finding]]:
    findings: list[Finding] = []
    pos = s.po_map()
    lines: dict = {(ln.po_number, ln.sku): ln for ln in s.po_lines}
    received: dict = defaultdict(lambda: ZERO)
    received_value: dict = defaultdict(lambda: ZERO)
    for r in s.receipts:
        key = f"{r.receipt_number}/{r.sku}"
        if r.po_number not in pos:
            findings.append(Finding("three_way_match", "receipt_without_po", "error", "goods_receipt", key,
                                    f"Goods receipt {r.receipt_number} ({r.received_qty} x {r.sku}) references "
                                    f"{r.po_number}, which does not exist", quantity=r.received_qty,
                                    details={"po_number": r.po_number, "sku": r.sku}))
            continue
        ln = lines.get((r.po_number, r.sku))
        if ln is None:
            findings.append(Finding("three_way_match", "receipt_sku_not_on_po", "error", "goods_receipt", key,
                                    f"{r.sku} was received against {r.po_number} but is not on that PO",
                                    quantity=r.received_qty))
            continue
        received[(r.po_number, r.sku)] += r.received_qty
        received_value[r.po_number] += r.received_qty * ln.unit_cost
    invoiced: dict = defaultdict(lambda: ZERO)
    inv_numbers: dict = defaultdict(list)
    for i in s.invoices:
        if i.invoice_type != "AP":
            continue
        if i.reference_number not in pos:
            findings.append(Finding("three_way_match", "invoice_without_po", "error", "invoice", i.invoice_number,
                                    f"Supplier invoice {i.invoice_number} references {i.reference_number}, which is not "
                                    "a known purchase order", amount=i.amount))
            continue
        invoiced[i.reference_number] += i.amount
        inv_numbers[i.reference_number].append(i.invoice_number)

    rows = []
    for po_no, po in sorted(pos.items()):
        po_lines = [ln for k, ln in lines.items() if k[0] == po_no]
        ordered_value = sum((ln.ordered_qty * ln.unit_cost for ln in po_lines), ZERO)
        for ln in po_lines:
            rq = received[(po_no, ln.sku)]
            if rq > ln.ordered_qty:
                findings.append(Finding("three_way_match", "over_receipt", "error", "purchase_order",
                                        f"{po_no}/{ln.sku}", f"Received {rq} of {ln.sku} against {ln.ordered_qty} ordered",
                                        quantity=rq - ln.ordered_qty))
        rv, iv = money(received_value[po_no]), money(invoiced[po_no])
        variance = iv - rv
        status = "matched"
        if abs(variance) > _tol(rv):
            if variance > 0:
                status = "over_invoiced"
                findings.append(Finding(
                    "three_way_match", "price_variance", "error", "purchase_order", po_no,
                    f"{po_no}: invoiced {iv} vs received value {rv} at PO prices ({money(variance)} more, "
                    f"{(variance / rv * 100).quantize(Decimal('0.1')) if rv else 'n/a'} %)",
                    amount=money(variance), details={"invoices": inv_numbers[po_no], "supplier": po.supplier_code}))
            else:
                status = "partly_invoiced"  # GRNI accrual: goods received, invoice not yet (fully) received
        rq_total = sum((received[(po_no, ln.sku)] for ln in po_lines), ZERO)
        oq_total = sum((ln.ordered_qty for ln in po_lines), ZERO)
        if rq_total < oq_total:
            status = "open" if rq_total == 0 else ("partly_received" if status == "matched" else status)
        rows.append({"po_number": po_no, "supplier": po.supplier_code, "order_date": po.order_date.isoformat(),
                     "ordered_qty": str(oq_total), "received_qty": str(rq_total), "ordered_value": str(money(ordered_value)),
                     "received_value": str(rv), "invoiced": str(iv), "variance": str(money(variance)), "status": status})
    open_rows = [r for r in rows if r["status"] in ("open", "partly_received")]
    if open_rows:
        findings.append(Finding("three_way_match", "open_purchase_orders", "info", "purchase_order", "summary",
                                f"{len(open_rows)} purchase order(s) not yet fully received at the end of the data",
                                amount=sum((Decimal(r["ordered_value"]) - Decimal(r["received_value"]) for r in open_rows), ZERO),
                                details={"po_numbers": [r["po_number"] for r in open_rows]}))
    return rows, findings


def order_to_cash(s: State, period: Period) -> tuple[list[dict], list[Finding]]:
    findings: list[Finding] = []
    sos = s.so_map()
    lines = {(ln.so_number, ln.sku): ln for ln in s.so_lines}
    shipped: dict = defaultdict(lambda: ZERO)
    shipped_value: dict = defaultdict(lambda: ZERO)
    for f in s.fulfilments:
        key = f"{f.shipment_number}/{f.sku}"
        ln = lines.get((f.so_number, f.sku))
        if f.so_number not in sos or ln is None:
            findings.append(Finding("order_to_cash", "shipment_without_order", "error", "fulfilment", key,
                                    f"Shipment {f.shipment_number} of {f.sku} references {f.so_number}, which has no "
                                    "such order line", quantity=f.fulfilled_qty))
            continue
        shipped[(f.so_number, f.sku)] += f.fulfilled_qty
        shipped_value[f.so_number] += f.fulfilled_qty * ln.unit_price * (1 - ln.discount_pct)  # fraction 0-1
    invoiced: dict = defaultdict(lambda: ZERO)
    for i in s.invoices:
        if i.invoice_type != "AR":
            continue
        if i.reference_number not in sos:
            findings.append(Finding("order_to_cash", "invoice_without_order", "error", "invoice", i.invoice_number,
                                    f"Sales invoice {i.invoice_number} references {i.reference_number}, which is not a "
                                    "known sales order", amount=i.amount))
            continue
        invoiced[i.reference_number] += i.amount
    counts: dict = defaultdict(int)
    unshipped_qty = ZERO
    unbilled = ZERO
    for so_no in sorted(sos):
        so_lines = [ln for k, ln in lines.items() if k[0] == so_no]
        for ln in so_lines:
            sq = shipped[(so_no, ln.sku)]
            if sq > ln.quantity:
                findings.append(Finding("order_to_cash", "over_shipment", "error", "sales_order", f"{so_no}/{ln.sku}",
                                        f"Shipped {sq} of {ln.sku} against {ln.quantity} ordered",
                                        quantity=sq - ln.quantity))
            unshipped_qty += max(ZERO, ln.quantity - sq)
        sv, iv = money(shipped_value[so_no]), money(invoiced[so_no])
        variance = iv - sv
        if variance > _tol(sv):
            counts["over_billed"] += 1
            findings.append(Finding("order_to_cash", "billing_variance", "error", "sales_order", so_no,
                                    f"{so_no}: invoiced {iv} vs shipped value {sv} at order prices", amount=variance))
        elif -variance > _tol(sv):
            counts["unbilled"] += 1
            unbilled += -variance
        ordered = sum((ln.quantity for ln in so_lines), ZERO)
        shipped_total = sum((shipped[(so_no, ln.sku)] for ln in so_lines), ZERO)
        counts["fully_shipped" if shipped_total >= ordered else ("partly_shipped" if shipped_total else "unshipped")] += 1
    if counts["unbilled"]:
        findings.append(Finding("order_to_cash", "unbilled_shipments", "warning", "sales_order", "summary",
                                f"{counts['unbilled']} sales order(s) shipped but not fully invoiced",
                                amount=money(unbilled)))
    if counts["unshipped"] or counts["partly_shipped"]:
        findings.append(Finding("order_to_cash", "open_sales_orders", "info", "sales_order", "summary",
                                f"{counts['unshipped']} unshipped and {counts['partly_shipped']} partly shipped sales "
                                "order(s) at the end of the data", quantity=unshipped_qty))
    summary = {"orders": len(sos), **{k: v for k, v in counts.items()}, "unshipped_qty": str(unshipped_qty)}
    return [summary], findings


def payments_check(s: State, period: Period) -> tuple[dict, list[Finding]]:
    findings: list[Finding] = []
    invoices = s.invoice_map()
    paid: dict = defaultdict(lambda: ZERO)
    for p in s.payments:
        inv = invoices.get(p.invoice_number)
        if inv is None:
            findings.append(Finding("payments", "unapplied_payment", "error", "payment", p.payment_number,
                                    f"Payment {p.payment_number} ({p.direction} {p.amount}) references unknown invoice "
                                    f"{p.invoice_number}; posted to an unapplied account", amount=p.amount))
            continue
        paid[inv.invoice_number] += p.amount
    as_of = period.end or date.max
    open_items = {"AR": [], "AP": []}
    for inv in s.invoices:
        outstanding = inv.amount - paid[inv.invoice_number]
        if outstanding < -Decimal("0.005"):
            findings.append(Finding("payments", "overpayment", "error", "invoice", inv.invoice_number,
                                    f"Invoice {inv.invoice_number} for {inv.amount} has been paid {paid[inv.invoice_number]}",
                                    amount=-outstanding))
        elif outstanding > Decimal("0.005"):
            days_overdue = (as_of - inv.due_date).days if period.end else 0
            open_items[inv.invoice_type].append({
                "invoice_number": inv.invoice_number, "counterparty": inv.counterparty_code,
                "due_date": inv.due_date.isoformat(), "outstanding": str(money(outstanding)),
                "days_overdue": max(0, days_overdue)})
    for typ, code, who in (("AR", "overdue_receivable", "customer"), ("AP", "overdue_payable", "supplier")):
        overdue = [x for x in open_items[typ] if x["days_overdue"] > 0]
        by_cp: dict = defaultdict(list)
        for x in overdue:
            by_cp[x["counterparty"]].append(x)
        for cp, items in sorted(by_cp.items()):
            amt = sum((Decimal(x["outstanding"]) for x in items), ZERO)
            worst = max(x["days_overdue"] for x in items)
            findings.append(Finding("payments", code, "warning", who, cp,
                                    f"{len(items)} {typ} invoice(s) of {cp} overdue at {as_of}, total {money(amt)}, "
                                    f"up to {worst} days", amount=money(amt),
                                    details={"invoices": [x["invoice_number"] for x in items], "max_days": worst}))

    def bucket(items):
        b = {"current": ZERO, "1-30": ZERO, "31-60": ZERO, "61+": ZERO}
        for x in items:
            d = x["days_overdue"]
            k = "current" if d == 0 else "1-30" if d <= 30 else "31-60" if d <= 60 else "61+"
            b[k] += Decimal(x["outstanding"])
        return {k: str(money(v)) for k, v in b.items()}

    aging = {t: {"open_count": len(open_items[t]), "buckets": bucket(open_items[t])} for t in ("AR", "AP")}
    return aging, findings


def kpis(entries: list[Entry], period: Period) -> dict:
    b = balances(entries)
    g = lambda a: b.get(a, ZERO)  # noqa: E731
    revenue, cogs, ppv = g("4000"), g("5000"), g("5100")
    gross = revenue - cogs - ppv
    wc = g("1000") + g("1100") + g("1200") + g("1300") - g("2000") - g("2100") - g("2200")
    return {
        "revenue": str(money(revenue)), "cogs": str(money(cogs)), "purchase_price_variance": str(money(ppv)),
        "gross_profit": str(money(gross)),
        "gross_margin_pct": str((gross / revenue * 100).quantize(Decimal("0.01"))) if revenue else None,
        "cash": str(money(g("1000"))), "receivables": str(money(g("1100"))), "inventory_value": str(money(g("1200"))),
        "payables": str(money(g("2000"))), "grni": str(money(g("2100"))), "working_capital": str(money(wc)),
        "definitions": {
            "gross_profit": "revenue - COGS at standard cost - purchase price variance",
            "working_capital": "cash + receivables + inventory + supplier advances - payables - GRNI - unapplied receipts",
        },
    }


def weekly_series(entries: list[Entry], period: Period) -> list[dict]:
    if period.start is None or period.end is None:
        return []
    weeks: dict = {}
    for e in entries:
        if e.rule.startswith("OPEN"):
            continue
        wk = (e.entry_date - period.start).days // 7
        w = weeks.setdefault(wk, {"revenue": ZERO, "cogs": ZERO, "cash_in": ZERO, "cash_out": ZERO})
        for ln in e.lines:
            if ln.account == "4000":
                w["revenue"] += ln.credit - ln.debit
            elif ln.account == "5000":
                w["cogs"] += ln.debit - ln.credit
            elif ln.account == "1000":
                w["cash_in"] += ln.debit
                w["cash_out"] += ln.credit
    out = []
    n_weeks = ((period.end - period.start).days + 6) // 7
    cash = balances([e for e in entries if e.rule.startswith("OPEN")]).get("1000", ZERO)
    for wk in range(n_weeks):
        w = weeks.get(wk, {"revenue": ZERO, "cogs": ZERO, "cash_in": ZERO, "cash_out": ZERO})
        cash += w["cash_in"] - w["cash_out"]
        start = period.start + timedelta(days=7 * wk)
        out.append({"week": wk + 1, "start": start.isoformat(), **{k: str(money(v)) for k, v in w.items()},
                    "closing_cash": str(money(cash))})
    return out
