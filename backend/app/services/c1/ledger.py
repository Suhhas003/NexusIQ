"""Deterministic double-entry posting rules (C1).

Every committed business event becomes exactly one balanced journal entry. Inventory is valued at standard cost
(`products.unit_cost`); differences between the PO price and standard cost go to purchase price variance.

| Event | Rule | Debit | Credit |
|---|---|---|---|
| Opening cash balance | OPEN_CASH | 1000 Cash | 3000 Opening equity |
| Opening inventory snapshot | OPEN_INV | 1200 Inventory (qty x std) | 3000 Opening equity |
| Goods receipt | GR | 1200 Inventory (qty x std); 5100 PPV if PO price > std | 2100 GRNI (qty x PO price); 5100 if PO price < std |
| Supplier (AP) invoice | AP_INV | 2100 GRNI | 2000 Accounts payable |
| Supplier payment (OUT) | AP_PAY | 2000 AP (1300 Supplier advances if the invoice is unknown) | 1000 Cash |
| Shipment / fulfilment | SHIP | 5000 COGS (qty x std) | 1200 Inventory |
| Sales (AR) invoice | AR_INV | 1100 Accounts receivable | 4000 Revenue |
| Customer payment (IN) | AR_PAY | 1000 Cash | 1100 AR (2200 Unapplied receipts if the invoice is unknown) |

Entry date: the local calendar date (organization timezone) of the event. Snapshots are positions at the *start*
of their `as_of` date, so period [start, end) movements roll the opening snapshot forward to the closing one.
Opening balances are dated the day before the period starts, i.e. balances as at the close of that day.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.services.c1.state import ZERO, State, money

ACCOUNTS: dict[str, tuple[str, str]] = {  # code -> (name, type)
    "1000": ("Cash and bank", "asset"),
    "1100": ("Accounts receivable", "asset"),
    "1200": ("Inventory", "asset"),
    "1300": ("Supplier advances / unapplied payments", "asset"),
    "2000": ("Accounts payable", "liability"),
    "2100": ("Goods received not invoiced (GRNI)", "liability"),
    "2200": ("Unapplied customer receipts", "liability"),
    "3000": ("Opening balance equity", "equity"),
    "4000": ("Sales revenue", "income"),
    "5000": ("Cost of goods sold", "expense"),
    "5100": ("Purchase price variance", "expense"),
}
DEBIT_NORMAL = {"asset", "expense"}
RULE_RANK = {"OPEN_CASH": 0, "OPEN_INV": 0, "GR": 1, "AP_INV": 2, "SHIP": 3, "AR_INV": 4, "AP_PAY": 5, "AR_PAY": 5}


@dataclass
class Line:
    account: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    sku: str | None = None
    quantity: Decimal | None = None
    counterparty: str | None = None


@dataclass
class Entry:
    entry_date: date
    rule: str
    source_type: str
    source_key: str
    description: str
    lines: list[Line] = field(default_factory=list)
    is_synthetic: bool = False

    @property
    def total_debit(self) -> Decimal:
        return sum((ln.debit for ln in self.lines), ZERO)

    @property
    def total_credit(self) -> Decimal:
        return sum((ln.credit for ln in self.lines), ZERO)

    @property
    def balanced(self) -> bool:
        return self.total_debit == self.total_credit


@dataclass
class Finding:
    """An exception raised while posting or checking (persisted as ReconciliationException)."""

    check: str
    code: str
    severity: str
    object_type: str
    object_key: str
    message: str
    amount: Decimal | None = None
    quantity: Decimal | None = None
    details: dict = field(default_factory=dict)


@dataclass
class Period:
    start: date | None
    end: date | None  # exclusive: closing snapshot date, or the day after the last event
    opening_from_snapshots: bool


def determine_period(s: State) -> Period:
    snap_dates = sorted({x.as_of for x in s.inventory} | {x.as_of for x in s.cash})
    tx_dates = sorted(
        [s.local_date(r.received_at) for r in s.receipts] + [s.local_date(f.shipped_at) for f in s.fulfilments]
        + [i.invoice_date for i in s.invoices] + [p.payment_date for p in s.payments])
    if snap_dates:
        start = snap_dates[0]
        end = snap_dates[-1] if len(snap_dates) > 1 else (max(tx_dates) if tx_dates else start)
        if len(snap_dates) == 1 and tx_dates:
            end = date.fromordinal(max(tx_dates).toordinal() + 1)
        return Period(start, end, True)
    if tx_dates:
        return Period(tx_dates[0], date.fromordinal(tx_dates[-1].toordinal() + 1), False)
    return Period(None, None, False)


def post(s: State, period: Period) -> tuple[list[Entry], list[Finding]]:
    """Apply the posting rules. Returns entries in deterministic order and posting findings."""
    entries: list[Entry] = []
    findings: list[Finding] = []
    products = s.product_map()
    po_line_cost = {(ln.po_number, ln.sku): ln.unit_cost for ln in s.po_lines}
    pos = s.po_map()
    invoices = s.invoice_map()

    def in_period(d: date, kind: str, key: str) -> bool:
        if period.start and d < period.start:
            findings.append(Finding("posting", "before_period", "warning", kind, key,
                                    f"{kind} {key} is dated {d}, before the opening balance date {period.start}; "
                                    "its effect is assumed to be included in the opening balances and it is not posted"))
            return False
        if period.end and period.opening_from_snapshots and d >= period.end:
            findings.append(Finding("posting", "after_period", "info", kind, key,
                                    f"{kind} {key} is dated {d}, on or after the closing snapshot date {period.end}; "
                                    "not posted in this period"))
            return False
        return True

    def std_cost(sku: str, kind: str, key: str) -> Decimal | None:
        p = products.get(sku)
        if p is None:
            findings.append(Finding("posting", "unvalued_movement", "error", kind, key,
                                    f"SKU {sku} is not in the product master, so the movement cannot be valued "
                                    "and is not posted to the ledger", details={"sku": sku}))
            return None
        return p.unit_cost

    # Opening balances: dated the day before the period starts (balances "as at close of" that day).
    if period.start is not None:
        open_date = period.start - timedelta(days=1)
        for c in s.cash:
            if c.as_of == period.start:
                entries.append(Entry(open_date, "OPEN_CASH", "cash_balance", c.as_of.isoformat(),
                                     f"Opening cash balance at start of {c.as_of}",
                                     [Line("1000", debit=money(c.amount)), Line("3000", credit=money(c.amount))],
                                     c.is_synthetic))
        for inv in s.inventory:
            if inv.as_of != period.start or inv.on_hand_qty == 0:
                continue
            cost = std_cost(inv.sku, "inventory_snapshot", f"{inv.sku}@{inv.warehouse}@{inv.as_of}")
            if cost is None:
                continue
            v = money(inv.on_hand_qty * cost)
            entries.append(Entry(open_date, "OPEN_INV", "inventory_snapshot", f"{inv.sku}@{inv.warehouse}",
                                 f"Opening stock {inv.on_hand_qty} x {inv.sku} at standard cost {cost}",
                                 [Line("1200", debit=v, sku=inv.sku, quantity=inv.on_hand_qty),
                                  Line("3000", credit=v)], inv.is_synthetic))

    # P2P ----------------------------------------------------------------
    for r in s.receipts:
        d = s.local_date(r.received_at)
        key = f"{r.receipt_number}/{r.sku}"
        if not in_period(d, "goods_receipt", key):
            continue
        std = std_cost(r.sku, "goods_receipt", key)
        if std is None:
            continue
        po = pos.get(r.po_number)
        po_cost = po_line_cost.get((r.po_number, r.sku))
        supplier = po.supplier_code if po else None
        inv_value = money(r.received_qty * std)
        grni_value = money(r.received_qty * (po_cost if po_cost is not None else std))
        lines = [Line("1200", debit=inv_value, sku=r.sku, quantity=r.received_qty)]
        ppv = grni_value - inv_value
        if ppv > 0:
            lines.append(Line("5100", debit=ppv, sku=r.sku))
        elif ppv < 0:
            lines.append(Line("5100", credit=-ppv, sku=r.sku))
        lines.append(Line("2100", credit=grni_value, counterparty=supplier))
        basis = f"PO price {po_cost}" if po_cost is not None else "standard cost (no matching PO line)"
        entries.append(Entry(d, "GR", "goods_receipt", key,
                             f"Receipt {r.received_qty} x {r.sku} against {r.po_number}; GRNI at {basis}", lines,
                             r.is_synthetic))

    for i in s.invoices:
        if not in_period(i.invoice_date, "invoice", i.invoice_number):
            continue
        amt = money(i.amount)
        if i.invoice_type == "AP":
            entries.append(Entry(i.invoice_date, "AP_INV", "invoice", i.invoice_number,
                                 f"Supplier invoice from {i.counterparty_code} for {i.reference_number}",
                                 [Line("2100", debit=amt, counterparty=i.counterparty_code),
                                  Line("2000", credit=amt, counterparty=i.counterparty_code)], i.is_synthetic))
        else:
            entries.append(Entry(i.invoice_date, "AR_INV", "invoice", i.invoice_number,
                                 f"Sales invoice to {i.counterparty_code} for {i.reference_number}",
                                 [Line("1100", debit=amt, counterparty=i.counterparty_code),
                                  Line("4000", credit=amt, counterparty=i.counterparty_code)], i.is_synthetic))

    # O2C shipments --------------------------------------------------------
    so = s.so_map()
    for f in s.fulfilments:
        d = s.local_date(f.shipped_at)
        key = f"{f.shipment_number}/{f.sku}"
        if not in_period(d, "fulfilment", key):
            continue
        std = std_cost(f.sku, "fulfilment", key)
        if std is None:
            continue
        v = money(f.fulfilled_qty * std)
        cust = so[f.so_number].customer_code if f.so_number in so else None
        entries.append(Entry(d, "SHIP", "fulfilment", key,
                             f"Shipment {f.fulfilled_qty} x {f.sku} for {f.so_number} at standard cost {std}",
                             [Line("5000", debit=v, sku=f.sku, quantity=f.fulfilled_qty, counterparty=cust),
                              Line("1200", credit=v, sku=f.sku, quantity=-f.fulfilled_qty)], f.is_synthetic))

    # Payments -------------------------------------------------------------
    for p in s.payments:
        if not in_period(p.payment_date, "payment", p.payment_number):
            continue
        amt = money(p.amount)
        inv = invoices.get(p.invoice_number)
        cp = inv.counterparty_code if inv else None
        if p.direction == "OUT":
            acct = "2000" if inv is not None and inv.invoice_type == "AP" else "1300"
            entries.append(Entry(p.payment_date, "AP_PAY", "payment", p.payment_number,
                                 f"Payment of {p.invoice_number}" + ("" if acct == "2000" else " (invoice not found)"),
                                 [Line(acct, debit=amt, counterparty=cp), Line("1000", credit=amt)], p.is_synthetic))
        else:
            acct = "1100" if inv is not None and inv.invoice_type == "AR" else "2200"
            entries.append(Entry(p.payment_date, "AR_PAY", "payment", p.payment_number,
                                 f"Receipt for {p.invoice_number}" + ("" if acct == "1100" else " (invoice not found)"),
                                 [Line("1000", debit=amt), Line(acct, credit=amt, counterparty=cp)], p.is_synthetic))

    entries.sort(key=lambda e: (e.entry_date, RULE_RANK[e.rule], e.source_type, e.source_key))
    return entries, findings


def balances(entries: list[Entry], before: date | None = None) -> dict[str, Decimal]:
    """Signed balance per account (debit-normal accounts positive when debit > credit)."""
    raw: dict[str, Decimal] = {}
    for e in entries:
        if before is not None and e.entry_date >= before:
            continue
        for ln in e.lines:
            raw[ln.account] = raw.get(ln.account, ZERO) + ln.debit - ln.credit
    return {a: (v if ACCOUNTS[a][1] in DEBIT_NORMAL else -v) for a, v in raw.items()}


def trial_balance(entries: list[Entry], before: date | None = None) -> dict:
    rows = []
    td = tc = ZERO
    for code, (name, typ) in ACCOUNTS.items():
        dr = sum((ln.debit for e in entries if before is None or e.entry_date < before
                  for ln in e.lines if ln.account == code), ZERO)
        cr = sum((ln.credit for e in entries if before is None or e.entry_date < before
                  for ln in e.lines if ln.account == code), ZERO)
        if dr == 0 and cr == 0:
            continue
        td += dr
        tc += cr
        bal = dr - cr if typ in DEBIT_NORMAL else cr - dr
        rows.append({"account": code, "name": name, "type": typ, "debit": str(dr), "credit": str(cr),
                     "balance": str(bal)})
    return {"accounts": rows, "total_debit": str(td), "total_credit": str(tc), "balanced": td == tc}
