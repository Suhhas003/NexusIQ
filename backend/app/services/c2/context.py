"""Collect the facts a decision needs, each with its provenance.

`build_context` reads the committed business records (via the C1 `State`) and the latest reconciliation run, and
produces an `EvidenceContext`: plain values plus where each one came from. Gates (`gates.py`) and the value-of-
information model (`voi.py`) are pure functions of this context, so controlled scenarios can be tested by building a
context directly, without a database.

Provenance kinds:
* ``declared``  - a value present in the imported master data (e.g. supplier lead time in the suppliers file);
* ``derived``   - computed from transactions (e.g. lead time observed from PO date to first goods receipt);
* ``submitted`` - entered by a user for this decision request (never written back to the source data);
* ``computed``  - an aggregate of transactions (e.g. daily demand, open payables).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Organization, ReconciliationException, ReconciliationRun
from app.services.c1.run import latest_run
from app.services.c1.state import State, load_state

DEMAND_WINDOW_WEEKS = 8


@dataclass
class Source:
    kind: str  # declared | derived | submitted | computed
    detail: str
    dataset_version_id: str | None = None
    rows: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "detail": self.detail, "dataset_version_id": self.dataset_version_id,
                "rows": self.rows[:20]}


@dataclass
class Fact:
    value: object
    source: Source
    as_of: date | None = None  # when the value was true (snapshots), for freshness


@dataclass
class Flow:
    day: date
    amount: float  # positive = cash in, negative = cash out
    reference: str


@dataclass
class EvidenceContext:
    decision_type: str
    sku: str | None
    as_of: date
    is_synthetic: bool = False
    data_fingerprint: str = ""
    # reconciliation
    reconciliation_run_id: str | None = None
    reconciliation_stale: bool | None = None  # None = no run
    sku_errors: list[dict] = field(default_factory=list)  # error-level C1 exceptions about this SKU
    # product
    product_exists: bool = False
    unit_cost: Fact | None = None
    unit_price: Fact | None = None
    purchase_cost: Fact | None = None  # latest PO price, falls back to standard cost
    substitute_sku: Fact | None = None
    complement_sku: Fact | None = None
    # demand
    daily_demand: list[float] = field(default_factory=list)  # last DEMAND_WINDOW_WEEKS weeks, oldest first
    history_weeks: float = 0.0  # weeks between first sale of the SKU and as_of
    promo_weeks: int = 0
    non_promo_weeks: int = 0
    # stock
    on_hand: Fact | None = None  # latest snapshot on or before as_of, rolled forward with known movements
    on_hand_alternative: Fact | None = None  # disputed value from reconciliation (rolled-forward expectation)
    pipeline: list[dict] = field(default_factory=list)  # open PO quantities: {po, qty, order_date}
    data_end: date | None = None  # last day before as_of with any recorded sale, receipt or shipment (org-wide)
    demand_window_end: date | None = None  # demand is sampled from the weeks before this date
    # supplier
    supplier_code: Fact | None = None
    lead_time_declared: Fact | None = None
    lead_time_observed: list[float] = field(default_factory=list)
    lead_time_observed_source: Source | None = None
    terms_declared: Fact | None = None
    terms_observed: list[float] = field(default_factory=list)
    terms_observed_source: Source | None = None
    capacity: Fact | None = None
    # cash
    cash: Fact | None = None
    min_cash: Fact | None = None
    flows: list[Flow] = field(default_factory=list)  # open payables / receivables by due date
    invoices_loaded: bool = False
    # user-supplied values for this request: item_key -> Fact
    submitted: dict[str, Fact] = field(default_factory=dict)


def _src(kind: str, detail: str, rows: list) -> Source:
    versions = {str(r.dataset_version_id) for r in rows if getattr(r, "dataset_version_id", None)}
    return Source(kind, detail, next(iter(versions)) if len(versions) == 1 else None,
                  sorted(r.source_row for r in rows if getattr(r, "source_row", None) is not None))


def default_as_of(s: State) -> date | None:
    """The latest snapshot date: the point the committed data describes ("current state" of the dataset)."""
    dates = [x.as_of for x in s.inventory] + [c.as_of for c in s.cash]
    return max(dates) if dates else None


def build_context(db: Session, org: Organization, decision_type: str, sku: str | None, as_of: date | None,
                  submissions: list | None = None, state: State | None = None) -> EvidenceContext:
    s = state or load_state(db, org)
    as_of = as_of or default_as_of(s) or date.today()
    ctx = EvidenceContext(decision_type=decision_type, sku=sku, as_of=as_of, is_synthetic=s.is_synthetic,
                          data_fingerprint=s.fingerprint)
    run: ReconciliationRun | None = latest_run(db, org.id)
    if run is not None:
        ctx.reconciliation_run_id = str(run.id)
        ctx.reconciliation_stale = run.data_fingerprint != s.fingerprint
        if sku:
            exc = db.scalars(select(ReconciliationException).where(
                ReconciliationException.run_id == run.id, ReconciliationException.severity == "error")).all()
            ctx.sku_errors = [
                {"code": e.code, "object_key": e.object_key, "message": e.message, "quantity": e.quantity,
                 "details": e.details}
                for e in exc if e.object_key == sku or e.object_key.startswith(f"{sku}@") or
                (e.details or {}).get("sku") == sku]
    fill_from_state(ctx, s)
    for sub in submissions or []:
        ctx.submitted[sub.item_key] = Fact(float(sub.value), Source(
            "submitted", f"Entered for this request{': ' + sub.note if sub.note else ''}"), as_of)
    return ctx


def fill_from_state(ctx: EvidenceContext, s: State) -> None:  # noqa: C901 - one linear pass per fact family
    sku, as_of = ctx.sku, ctx.as_of
    products = s.product_map()
    p = products.get(sku) if sku else None
    if p is not None:
        ctx.product_exists = True
        src = _src("declared", "Product master", [p])
        ctx.unit_cost = Fact(float(p.unit_cost), src)
        ctx.unit_price = Fact(float(p.unit_price), src)
        ctx.substitute_sku = Fact(p.substitute_sku, src) if p.substitute_sku else None
        ctx.complement_sku = Fact(p.complement_sku, src) if p.complement_sku else None

    activity = ([o.order_date for o in s.sales_orders] + [s.local_date(r.received_at) for r in s.receipts]
                + [s.local_date(f.shipped_at) for f in s.fulfilments])
    ctx.data_end = max((d for d in activity if d < as_of), default=None)

    # demand: sales order lines by order date, over the last weeks that have records
    so_dates = {o.so_number: o.order_date for o in s.sales_orders}
    lines = [ln for ln in s.so_lines if ln.sku == sku and so_dates.get(ln.so_number) and so_dates[ln.so_number] < as_of]
    if lines:
        first = min(so_dates[ln.so_number] for ln in lines)
        end = min(as_of, ctx.data_end + timedelta(days=1)) if ctx.data_end else as_of
        ctx.demand_window_end = end
        ctx.history_weeks = round((end - first).days / 7, 1)
        start = max(end - timedelta(weeks=DEMAND_WINDOW_WEEKS), first)
        per_day: dict = defaultdict(float)
        promo_week: dict = defaultdict(bool)
        for ln in lines:
            d = so_dates[ln.so_number]
            week = (d - first).days // 7
            promo_week[week] = promo_week[week] or ln.discount_pct > 0
            if d >= start:
                per_day[d] += float(ln.quantity)
        n_days = (end - start).days
        ctx.daily_demand = [per_day.get(start + timedelta(days=i), 0.0) for i in range(n_days)]
        ctx.promo_weeks = sum(1 for v in promo_week.values() if v)
        ctx.non_promo_weeks = sum(1 for v in promo_week.values() if not v)

    # supplier: the supplier on the most recent PO for this SKU
    po_by_no = s.po_map()
    sku_lines = [ln for ln in s.po_lines if ln.sku == sku and ln.po_number in po_by_no
                 and po_by_no[ln.po_number].order_date <= as_of]
    sup = None
    if sku_lines:
        last = max(sku_lines, key=lambda ln: (po_by_no[ln.po_number].order_date, ln.po_number))
        po = po_by_no[last.po_number]
        ctx.supplier_code = Fact(po.supplier_code, _src("derived", f"Supplier on the latest PO {po.po_number}", [po]))
        ctx.purchase_cost = Fact(float(last.unit_cost), _src("derived", f"Unit cost on {po.po_number}", [last]))
        sup = next((x for x in s.suppliers if x.code == po.supplier_code), None)
    elif ctx.unit_cost is not None:
        ctx.purchase_cost = Fact(ctx.unit_cost.value, Source("declared", "Standard cost (no PO for this SKU yet)"))

    if sup is not None:
        sup_src = _src("declared", f"Supplier master {sup.code}", [sup])
        if sup.lead_time_days is not None:
            ctx.lead_time_declared = Fact(float(sup.lead_time_days), sup_src)
        if sup.payment_terms_days is not None:
            ctx.terms_declared = Fact(float(sup.payment_terms_days), sup_src)
        if sup.capacity_per_week is not None:
            ctx.capacity = Fact(float(sup.capacity_per_week), sup_src)
        first_receipt: dict = {}
        rec_rows: dict = {}
        for r in s.receipts:
            d = s.local_date(r.received_at)
            if d <= as_of and (r.po_number not in first_receipt or d < first_receipt[r.po_number]):
                first_receipt[r.po_number], rec_rows[r.po_number] = d, r
        pos = [x for x in s.purchase_orders if x.supplier_code == sup.code and x.po_number in first_receipt]
        ctx.lead_time_observed = [float((first_receipt[x.po_number] - x.order_date).days) for x in pos]
        if pos:
            ctx.lead_time_observed_source = _src(
                "derived", f"Order date to first goods receipt on {len(pos)} {sup.code} purchase orders",
                [rec_rows[x.po_number] for x in pos])
        ap = [i for i in s.invoices if i.invoice_type == "AP" and i.counterparty_code == sup.code
              and i.invoice_date <= as_of]
        ctx.terms_observed = [float((i.due_date - i.invoice_date).days) for i in ap]
        if ap:
            ctx.terms_observed_source = _src("derived", f"Due date minus invoice date on {len(ap)} {sup.code} invoices",
                                             ap)

    # open PO quantities for this SKU (ordered - received up to as_of)
    received: dict = defaultdict(float)
    for r in s.receipts:
        if r.sku == sku and s.local_date(r.received_at) <= as_of:
            received[r.po_number] += float(r.received_qty)
    for ln in sku_lines:
        left = float(ln.ordered_qty) - received[ln.po_number]
        if left > 0:
            ctx.pipeline.append({"po": ln.po_number, "qty": left,
                                 "order_date": po_by_no[ln.po_number].order_date.isoformat()})

    # on hand: latest snapshot on or before as_of, plus known receipts - shipments after it
    snaps = [x for x in s.inventory if x.sku == sku and x.as_of <= as_of]
    if snaps:
        d0 = max(x.as_of for x in snaps)
        rows = [x for x in snaps if x.as_of == d0]
        qty = sum(float(x.on_hand_qty) for x in rows)
        moved = sum(float(r.received_qty) for r in s.receipts if r.sku == sku and d0 <= s.local_date(r.received_at)
                    < as_of) - sum(float(f.fulfilled_qty) for f in s.fulfilments
                                   if f.sku == sku and d0 <= s.local_date(f.shipped_at) < as_of)
        detail = f"Inventory snapshot of {d0.isoformat()}" + (f", rolled forward {moved:+g} units of recorded "
                                                               f"movements" if moved else "")
        ctx.on_hand = Fact(max(qty + moved, 0.0), _src("declared", detail, rows), d0)
        for e in ctx.sku_errors:
            # inventory_mismatch quantity = counted closing - rolled-forward expectation, at the snapshot date
            if (e["code"] == "inventory_mismatch" and e.get("quantity") is not None
                    and (e.get("details") or {}).get("to") == d0.isoformat()):
                expected = qty - float(e["quantity"])
                if expected != qty:
                    ctx.on_hand_alternative = Fact(max(expected + moved, 0.0), Source(
                        "derived", "Reconciliation roll-forward (opening + receipts - shipments) disagrees with the "
                        "count"), d0)

    # cash
    cash_rows = [c for c in s.cash if c.as_of <= as_of]
    if cash_rows:
        c = max(cash_rows, key=lambda x: x.as_of)
        csrc = _src("declared", f"Cash balance of {c.as_of.isoformat()}", [c])
        ctx.cash = Fact(float(c.amount), csrc, c.as_of)
        if c.min_cash_reserve is not None:
            ctx.min_cash = Fact(float(c.min_cash_reserve), csrc, c.as_of)

    # open payables / receivables after as_of, by due date
    paid: dict = defaultdict(float)
    for pmt in s.payments:
        if pmt.payment_date <= as_of:
            paid[pmt.invoice_number] += float(pmt.amount)
    ctx.invoices_loaded = bool(s.invoices)
    for inv in s.invoices:
        if inv.invoice_date > as_of:
            continue
        left = float(inv.amount) - paid[inv.invoice_number]
        if left <= 0.005:
            continue
        sign = -1.0 if inv.invoice_type == "AP" else 1.0
        ctx.flows.append(Flow(max(inv.due_date, as_of), sign * left, inv.invoice_number))


def unrecorded_days(ctx: EvidenceContext) -> int:
    """Days between the last recorded activity (or the stock snapshot, if later) and the decision date: movements
    in this gap are not in the data, so the stock position has to be estimated."""
    if ctx.on_hand is None or ctx.on_hand.as_of is None:
        return 0
    known_until = max(ctx.on_hand.as_of, ctx.data_end + timedelta(days=1)) if ctx.data_end else ctx.on_hand.as_of
    return max((ctx.as_of - known_until).days, 0)


def lead_time_summary(ctx: EvidenceContext) -> dict:
    obs = ctx.lead_time_observed
    return {"n": len(obs), "median": median(obs) if obs else None, "min": min(obs) if obs else None,
            "max": max(obs) if obs else None}


def to_decimal(x: float) -> Decimal:
    return Decimal(str(round(x, 2)))
