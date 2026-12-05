"""The planning problem: a replenishment decision over a short horizon under cash, stock and supplier limits.

A ``Problem`` is a plain, database-free description that the CP-SAT model (``cpsat.py``), the deterministic evaluator
(``evaluate.py``) and the SimPy simulator (``simulate.py``) all read. ``build`` derives it from the organization's
committed records through the C2 evidence context, so every input keeps its provenance.

Time is in whole days. Day 0 is the planning date (the latest stock / cash snapshot). Money is in the organization's
currency; the solver works in hundredths (paise) internally.

Modelling conventions (stated in every result):
* demand per day is the 8-week moving average of sales units (a predictive forecast), times an optional uplift and
  plus optional C3 promotion effects; unmet demand is lost, not back-ordered;
* sales are collected ``collect_lag`` days after the sale (median observed receivable delay);
* an order placed on day t arrives on day t + lead time and is paid on arrival + supplier payment terms;
* supplier capacity is per calendar week of order placement; a supplier without a declared capacity is unconstrained.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from statistics import mean, median

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Intervention, Organization
from app.services.c1.state import State, load_state
from app.services.c2.context import EvidenceContext, build_context, default_as_of


@dataclass
class Item:
    sku: str
    name: str
    price: list[float]  # selling price per day (promotion days may be lower)
    cost: float  # purchase cost per unit (latest PO price, else standard cost)
    on_hand: float
    demand: list[float]  # expected units per day
    supplier: str
    lead: int
    terms: int
    pipeline: list[tuple[int, float]] = field(default_factory=list)  # (arrival day, qty) of already-open POs
    sources: dict = field(default_factory=dict)

    @property
    def mean_demand(self) -> float:
        return mean(self.demand) if self.demand else 0.0


@dataclass
class Supplier:
    code: str
    capacity_week: float | None
    sources: dict = field(default_factory=dict)


# Default admin cost per purchase-order line when the user sets none, in the organization's currency (roughly the
# same real cost; an assumption the user can override per plan). Other currencies fall back to the INR figure.
DEFAULT_ORDER_COST = {"INR": 1000.0, "USD": 12.0, "GBP": 10.0, "EUR": 10.0, "BRL": 60.0}


def default_order_cost(currency: str) -> float:
    return DEFAULT_ORDER_COST.get((currency or "").upper(), DEFAULT_ORDER_COST["INR"])


@dataclass
class Settings:
    """What the decision maker sets. One alternative plan = one ``Settings``."""
    service_level: float = 0.95  # minimum fill rate per product on days after its earliest possible delivery
    cash_buffer: float = 0.0  # extra reserve on top of the minimum cash, as a share of it (0.2 = 20 % more)
    budget: float | None = None  # approved purchase spend over the horizon
    order_cost: float = 1000.0  # admin cost per purchase order line (objective only, not a cash flow)
    holding_rate: float = 0.24  # annual holding cost as a share of unit cost
    shortage_penalty: float = 0.2  # goodwill cost per lost unit, as a share of its price, on top of lost margin
    cover_days: float = 7.0  # stock wanted at the end of the horizon, in days of demand (soft)


@dataclass
class Problem:
    start: date
    horizon: int
    items: list[Item]
    suppliers: dict[str, Supplier]
    cash0: float
    min_cash: float
    flows: dict[int, float]  # known cash in (+) / out (-) by day; days >= horizon are after the plan window
    collect_lag: int
    is_synthetic: bool = False
    data_fingerprint: str = ""
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    demand_basis: str = "PREDICTIVE"

    def day(self, d: int) -> date:
        return self.start + timedelta(days=d)

    def shifted(self, offset: int, *, on_hand: dict[str, float], cash: float, flows: dict[int, float],
                pipeline: dict[str, list[tuple[int, float]]], demand_scale: dict[str, float] | None = None,
                lead_extra: dict[str, int] | None = None) -> Problem:
        """The same problem seen from day ``offset`` with a realised state (used for replanning)."""
        h = self.horizon - offset
        items = [replace(it, price=it.price[offset:], on_hand=on_hand[it.sku],
                         demand=[x * (demand_scale or {}).get(it.sku, 1.0) for x in it.demand[offset:]],
                         pipeline=pipeline.get(it.sku, []), lead=it.lead + (lead_extra or {}).get(it.supplier, 0))
                 for it in self.items]
        return replace(self, start=self.day(offset), horizon=h, items=items, cash0=cash, flows=flows)


def _median_int(xs: list[float]) -> int | None:
    return int(round(median(xs))) if xs else None


def _lead_terms(ctx: EvidenceContext) -> tuple[int | None, str, int | None, str]:
    if ctx.lead_time_declared is not None:
        lead, ls = int(round(ctx.lead_time_declared.value)), ctx.lead_time_declared.source.detail
    elif ctx.lead_time_observed:
        lead = _median_int(ctx.lead_time_observed)
        ls = f"median observed ({ctx.lead_time_observed_source.detail if ctx.lead_time_observed_source else ''})"
    else:
        lead, ls = None, "missing"
    if ctx.terms_declared is not None:
        terms, ts = int(round(ctx.terms_declared.value)), ctx.terms_declared.source.detail
    elif ctx.terms_observed:
        terms = _median_int(ctx.terms_observed)
        ts = f"median observed ({ctx.terms_observed_source.detail if ctx.terms_observed_source else ''})"
    else:
        terms, ts = None, "missing"
    return lead, ls, terms, ts


def _collect_lag(s: State) -> tuple[int, str]:
    first_pay: dict = {}
    for p in s.payments:
        if p.invoice_number not in first_pay or p.payment_date < first_pay[p.invoice_number]:
            first_pay[p.invoice_number] = p.payment_date
    lags = [(first_pay[i.invoice_number] - i.invoice_date).days for i in s.invoices
            if i.invoice_type == "AR" and i.invoice_number in first_pay]
    if lags:
        return max(int(round(median(lags))), 0), f"median days from customer invoice to payment ({len(lags)} invoices)"
    terms = [c.payment_terms_days for c in s.customers if c.payment_terms_days is not None]
    if terms:
        return int(round(median(terms))), "median declared customer payment terms (no payments recorded)"
    return 0, "assumed 0 (no customer payments or terms recorded)"


def build(db: Session, org: Organization, *, horizon: int, skus: list[str] | None = None,
          demand_uplift: float = 0.0, sku_uplift: dict[str, float] | None = None, min_cash: float | None = None,
          intervention_id=None, state: State | None = None) -> Problem:
    """Derive the planning problem from committed data. Raises ``AppError`` when a hard input is missing."""
    s = state or load_state(db, org)
    as_of = default_as_of(s)
    if as_of is None:
        raise AppError(422, "no_snapshot", "No inventory or cash snapshot in the committed data: nothing to plan from")
    wanted = skus or sorted({p.sku for p in s.products})
    if not wanted:
        raise AppError(422, "no_products", "No products in the committed data")
    known = {p.sku for p in s.products}
    unknown = [x for x in wanted if x not in known]
    if unknown:
        raise AppError(404, "unknown_sku", f"No product master row for {', '.join(unknown)}")

    items, suppliers, excluded, warnings = [], {}, [], []
    ctx0 = None
    uplift = sku_uplift or {}
    for sku in wanted:
        ctx = build_context(db, org, "inventory_replenishment", sku, as_of, state=s)
        ctx0 = ctx0 or ctx
        lead, lsrc, terms, tsrc = _lead_terms(ctx)
        reason = None
        if not ctx.daily_demand:
            reason = "no sales history"
        elif ctx.supplier_code is None:
            reason = "no purchase order, so no known supplier"
        elif lead is None:
            reason = f"no lead time for supplier {ctx.supplier_code.value} (declared or observed)"
        elif ctx.on_hand is None:
            reason = "no inventory snapshot"
        if reason:
            excluded.append({"sku": sku, "reason": reason})
            continue
        if terms is None:
            terms, tsrc = 0, "assumed 0 days (pay on receipt; no declared or observed terms)"
            warnings.append(f"{sku}: supplier payment terms unknown, assumed payment on receipt (conservative).")
        code = ctx.supplier_code.value
        if code not in suppliers:
            cap = ctx.capacity.value if ctx.capacity is not None else None
            suppliers[code] = Supplier(code, cap, {"capacity": ctx.capacity.source.detail if ctx.capacity else
                                                   "not declared: treated as unconstrained"})
            if cap is None:
                warnings.append(f"Supplier {code}: weekly capacity not declared; treated as unconstrained.")
        base = mean(ctx.daily_demand) * (1 + demand_uplift + uplift.get(sku, 0.0))
        pipeline = []
        for po in ctx.pipeline:
            eta = (date.fromisoformat(po["order_date"]) + timedelta(days=lead) - as_of).days
            pipeline.append((max(eta, 1), po["qty"]))
        items.append(Item(
            sku=sku, name=next(p.name for p in s.products if p.sku == sku), price=[ctx.unit_price.value] * horizon,
            cost=ctx.purchase_cost.value, on_hand=ctx.on_hand.value, demand=[base] * horizon, supplier=code,
            lead=lead, terms=terms, pipeline=pipeline,
            sources={"demand": f"mean units/day over the last {len(ctx.daily_demand)} days of sales"
                     + (f", uplift {demand_uplift + uplift.get(sku, 0.0):+.0%}" if demand_uplift or sku in uplift
                        else ""),
                     "on_hand": ctx.on_hand.source.detail, "cost": ctx.purchase_cost.source.detail,
                     "lead": lsrc, "terms": tsrc, "supplier": ctx.supplier_code.source.detail}))
    if not items:
        raise AppError(422, "nothing_to_plan", "No product has the sales history, supplier and lead time needed",
                       details={"excluded": excluded})
    if ctx0.cash is None:
        raise AppError(422, "missing_cash", "No cash balance in the committed data: the minimum-cash constraint "
                       "cannot be checked")
    mc = min_cash if min_cash is not None else (ctx0.min_cash.value if ctx0.min_cash is not None else None)
    if mc is None:
        raise AppError(422, "missing_min_cash", "No minimum cash reserve declared; enter one for this plan")
    flows: dict[int, float] = {}
    for f in ctx0.flows:
        d = (f.day - as_of).days
        flows[d] = flows.get(d, 0.0) + f.amount
    lag, lag_src = _collect_lag(s)
    p = Problem(
        start=as_of, horizon=horizon, items=items, suppliers=suppliers, cash0=ctx0.cash.value, min_cash=mc,
        flows=flows, collect_lag=lag, is_synthetic=s.is_synthetic, data_fingerprint=s.fingerprint,
        excluded=excluded, warnings=warnings,
        sources={"cash": ctx0.cash.source.detail, "min_cash": "entered for this plan" if min_cash is not None
                 else ctx0.min_cash.source.detail, "flows": f"{len(ctx0.flows)} open invoices by due date",
                 "collect_lag": lag_src})
    if not ctx0.invoices_loaded:
        p.warnings.append("No invoices loaded: open payables and receivables are not in the cash projection.")
    if intervention_id is not None:
        _apply_intervention(db, org, p, intervention_id)
    p.assumptions = assumptions(p)
    return p


def _apply_intervention(db: Session, org: Organization, p: Problem, intervention_id) -> None:
    """Overlay a C3 promotion from day 0: effects per day on the promoted product and its spillovers, and the
    promoted product's discounted price. The plan inherits the estimate's label."""
    i = db.get(Intervention, intervention_id)
    if i is None or i.organization_id != org.id:
        raise AppError(404, "not_found", "Intervention not found")
    if i.status != "succeeded" or i.source != "org_data" or not i.result or not i.result.get("impact"):
        raise AppError(422, "intervention_unusable", "Only a successful analysis on organization data with an "
                       "impact scenario can feed the planner")
    imp = i.result["impact"]
    days = min(int(imp["days"]), p.horizon)
    by_sku = {it.sku: it for it in p.items}
    applied = []
    for ln in imp["lines"]:
        it = by_sku.get(ln["sku"])
        if it is None:
            p.warnings.append(f"Promotion effect on {ln['sku']} not applied: product not in this plan.")
            continue
        for d in range(days):
            it.demand[d] = max(it.demand[d] + ln["effect_per_day"], 0.0)
            if ln["role"] == "target":
                it.price[d] = it.price[d] * (1 - imp["discount"])
        applied.append(f"{ln['sku']} {ln['effect_per_day']:+.2f}/day")
    if i.data_fingerprint and i.data_fingerprint != p.data_fingerprint:
        p.warnings.append("The promotion analysis was run on older data than this plan.")
    p.demand_basis = "CAUSAL" if i.label == "CAUSAL_ESTIMATE" else "PREDICTIVE"
    p.sources["intervention"] = {"id": str(i.id), "label": i.label, "days": days, "discount": imp["discount"],
                                 "applied": applied, "content_hash": i.content_hash}


def assumptions(p: Problem) -> list[str]:
    a = [
        "Demand per day is the recent moving average of sales units (a predictive forecast, not a causal estimate)"
        + (" with C3 promotion effects for the first days" if "intervention" in p.sources else "") + ".",
        "Unmet demand is lost (no back-orders); lost units cost their margin plus a goodwill penalty.",
        f"Customers pay {p.collect_lag} days after the sale ({p.sources.get('collect_lag')}).",
        "An order arrives after the supplier lead time and is paid on arrival plus the supplier payment terms.",
        "Supplier capacity applies per week of order placement.",
        "Cash is checked at the end of every day; liquidity at the horizon end counts receivables and payables "
        "created by the plan that fall after the horizon.",
        "Ordering cost is an administrative cost in the objective, not a cash flow.",
    ]
    return a


def round_demand(xs: list[float]) -> list[int]:
    """Integer demand per day whose running total tracks the expected running total (no drift from rounding)."""
    out, acc, done = [], 0.0, 0
    for x in xs:
        acc += x
        k = int(math.floor(acc + 0.5)) - done
        out.append(max(k, 0))
        done += out[-1]
    return out
