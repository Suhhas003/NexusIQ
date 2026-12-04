"""Evaluate a decision's evidence checklist.

Each requirement yields one item with status PASS / WARN / FAIL, the value used, its provenance, and - for values the
decision model treats as uncertain - a ``basis`` the value-of-information model reads (declared, submitted, observed,
unknown, stale, disputed). Readiness follows the gates only:

* any hard requirement FAIL      -> INSUFFICIENT
* otherwise any WARN             -> CONDITIONAL
* otherwise                      -> READY

Dimension metrics (completeness, freshness, consistency, provenance, coverage) are reported next to the status for
transparency; they never override a gate.
"""

from statistics import median

from app.services.c2.context import EvidenceContext, Fact, Source
from app.services.c2.requirements import (
    FRESH_DAYS,
    MIN_HISTORY_WEEKS,
    MIN_OBSERVATIONS,
    RECOMMENDED_HISTORY_WEEKS,
    REQUIREMENTS,
    STALE_LIMIT_DAYS,
    Requirement,
)


def _item(req: Requirement, status: str, message: str, *, value=None, display: str | None = None,
          source=None, age_days: int | None = None, basis: str | None = None, sources: list | None = None) -> dict:
    srcs = sources if sources is not None else ([source] if source is not None else [])
    return {
        "key": req.key, "label": req.label, "hard": req.hard, "dimension": req.dimension, "status": status,
        "message": message, "value": value, "display": display if display is not None else
        (None if value is None else str(value)), "age_days": age_days, "basis": basis,
        "sources": [s.as_dict() for s in srcs if s is not None],
        "acquirable": req.acquirable,
        "acquisition": {"cost": req.cost, "days": req.days, "action": req.action} if req.acquirable else None,
    }


def _fmt_days(x: float) -> str:
    return f"{x:g} days"


def _reconciliation(ctx: EvidenceContext, req: Requirement) -> dict:
    if ctx.reconciliation_run_id is None:
        return _item(req, "FAIL", "No successful reconciliation run. Recommendations need reconciled books first.")
    if ctx.reconciliation_stale:
        return _item(req, "FAIL", "Data was committed after the latest reconciliation run, so the reconciled state "
                                  "is out of date.", value=ctx.reconciliation_run_id, display="Stale run")
    return _item(req, "PASS", "The latest reconciliation run matches the committed data.",
                 value=ctx.reconciliation_run_id, display="Current run")


def _product(ctx: EvidenceContext, req: Requirement) -> dict:
    if not ctx.product_exists or ctx.unit_cost is None or ctx.unit_price is None:
        return _item(req, "FAIL", f"{ctx.sku} is not in the product master, so it has no cost or price.")
    margin = ctx.unit_price.value - (ctx.purchase_cost.value if ctx.purchase_cost else ctx.unit_cost.value)
    if margin <= 0:
        return _item(req, "WARN", "The unit price does not exceed the purchase cost; every unit sold loses money.",
                     value=margin, display=f"Margin {margin:,.2f} per unit", source=ctx.unit_price.source)
    return _item(req, "PASS", f"Cost {ctx.unit_cost.value:,.2f}, price {ctx.unit_price.value:,.2f}.",
                 value=margin, display=f"Margin {margin:,.2f} per unit", source=ctx.unit_price.source)


def _demand(ctx: EvidenceContext, req: Requirement) -> dict:
    w = ctx.history_weeks
    total = sum(ctx.daily_demand)
    end = ctx.demand_window_end or ctx.as_of
    src = Source("computed", f"Sales order lines for {ctx.sku} in the {len(ctx.daily_demand)} days before "
                             f"{end.isoformat()}")
    if w < MIN_HISTORY_WEEKS or total == 0:
        return _item(req, "FAIL", f"Only {w:g} weeks of sales history (at least {MIN_HISTORY_WEEKS} needed). More "
                                  "history cannot be requested; it has to accumulate.", value=w,
                     display=f"{w:g} weeks", source=src)
    mean = total / len(ctx.daily_demand)
    gap = (ctx.as_of - ctx.demand_window_end).days if ctx.demand_window_end else 0
    if gap > FRESH_DAYS:
        return _item(req, "WARN", f"No activity is recorded in the {gap} days before the decision date; demand is "
                                  f"taken from the {len(ctx.daily_demand)} days before that.", value=round(mean, 2),
                     display=f"{mean:.1f} units/day, {gap} days old", source=src, age_days=gap)
    if w < RECOMMENDED_HISTORY_WEEKS:
        return _item(req, "WARN", f"{w:g} weeks of history; {RECOMMENDED_HISTORY_WEEKS} weeks are recommended to "
                                  "capture weekly patterns.", value=round(mean, 2),
                     display=f"{mean:.1f} units/day over {w:g} weeks", source=src)
    return _item(req, "PASS", f"{w:g} weeks of history; recent demand averages {mean:.1f} units per day.",
                 value=round(mean, 2), display=f"{mean:.1f} units/day", source=src)


def _on_hand(ctx: EvidenceContext, req: Requirement) -> dict:
    sub = ctx.submitted.get("on_hand_qty")
    if sub is not None:
        return _item(req, "PASS", "Stock count entered for this decision.", value=sub.value,
                     display=f"{sub.value:g} units", source=sub.source, age_days=0, basis="submitted")
    oh = ctx.on_hand
    if oh is None:
        return _item(req, "FAIL", f"No inventory snapshot for {ctx.sku} on or before {ctx.as_of.isoformat()}.",
                     basis="unknown")
    age = (ctx.as_of - oh.as_of).days if oh.as_of else None
    if age is not None and age > STALE_LIMIT_DAYS:
        return _item(req, "FAIL", f"The latest stock snapshot is {age} days old (limit {STALE_LIMIT_DAYS}).",
                     value=oh.value, display=f"{oh.value:g} units", source=oh.source, age_days=age, basis="stale")
    if ctx.on_hand_alternative is not None:
        return _item(req, "WARN", f"Reconciliation disputes the count: the snapshot says {oh.value:g} units but "
                                  f"receipts and shipments imply {ctx.on_hand_alternative.value:g}.",
                     value=oh.value, display=f"{oh.value:g} or {ctx.on_hand_alternative.value:g} units",
                     sources=[oh.source, ctx.on_hand_alternative.source], age_days=age, basis="disputed")
    if age is not None and age > FRESH_DAYS:
        return _item(req, "WARN", f"The stock snapshot is {age} days old (fresh within {FRESH_DAYS}); stock since "
                                  "then is estimated from recorded movements.", value=oh.value,
                     display=f"{oh.value:g} units", source=oh.source, age_days=age, basis="stale")
    return _item(req, "PASS", f"{oh.value:g} units on hand.", value=oh.value, display=f"{oh.value:g} units",
                 source=oh.source, age_days=age, basis="declared")


def _supplier(ctx: EvidenceContext, req: Requirement) -> dict:
    if ctx.supplier_code is None:
        return _item(req, "FAIL", f"No purchase order for {ctx.sku}, so the supplier is unknown.")
    return _item(req, "PASS", f"Supplied by {ctx.supplier_code.value}.", value=ctx.supplier_code.value,
                 source=ctx.supplier_code.source)


def _declared_or_observed(ctx: EvidenceContext, req: Requirement, sub_key: str, declared: Fact | None,
                          observed: list[float], observed_source, noun: str) -> dict:
    sub = ctx.submitted.get(sub_key)
    if sub is not None:
        return _item(req, "PASS", f"{noun.capitalize()} confirmed for this decision.", value=sub.value,
                     display=_fmt_days(sub.value), source=sub.source, basis="submitted")
    n = len(observed)
    med = median(observed) if observed else None
    if declared is not None:
        if n >= MIN_OBSERVATIONS and med is not None and abs(med - declared.value) > max(2.0, 0.5 * declared.value):
            return _item(req, "WARN", f"Declared {noun} {declared.value:g} days disagrees with the observed median "
                                      f"{med:g} days over {n} orders.", value=declared.value,
                         display=f"{declared.value:g} declared, {med:g} observed",
                         sources=[declared.source, observed_source], basis="inconsistent")
        return _item(req, "PASS", f"Declared {noun}: {declared.value:g} days.", value=declared.value,
                     display=_fmt_days(declared.value), source=declared.source, basis="declared")
    if ctx.supplier_code is None:
        return _item(req, "FAIL", f"Supplier unknown, so the {noun} is unknown.", basis="unknown")
    if n >= MIN_OBSERVATIONS:
        return _item(req, "WARN", f"Not declared by the supplier. Observed {noun} over {n} records: median {med:g} "
                                  f"days (range {min(observed):g} to {max(observed):g}).", value=med,
                     display=f"~{med:g} days (observed)", source=observed_source, basis="observed")
    return _item(req, "FAIL", f"Not declared, and only {n} observation(s) to derive it from "
                              f"(at least {MIN_OBSERVATIONS} needed).", basis="unknown",
                 source=observed_source)


def _cash(ctx: EvidenceContext, req: Requirement) -> dict:
    bal = ctx.submitted.get("cash_balance") or ctx.cash
    reserve = ctx.submitted.get("min_cash_reserve") or ctx.min_cash
    if bal is None:
        return _item(req, "FAIL", f"No cash balance on or before {ctx.as_of.isoformat()}.")
    if reserve is None:
        return _item(req, "FAIL", "The minimum cash reserve is not recorded, so cash safety cannot be checked.",
                     value=bal.value, display=f"Balance {bal.value:,.0f}", source=bal.source)
    age = (ctx.as_of - bal.as_of).days if bal.as_of else None
    disp = f"Balance {bal.value:,.0f}, reserve {reserve.value:,.0f}"
    srcs = [bal.source] + ([reserve.source] if reserve.source is not bal.source else [])
    if age is not None and age > STALE_LIMIT_DAYS:
        return _item(req, "FAIL", f"The cash balance is {age} days old (limit {STALE_LIMIT_DAYS}).",
                     value=bal.value, display=disp, sources=srcs, age_days=age)
    if age is not None and age > FRESH_DAYS:
        return _item(req, "WARN", f"The cash balance is {age} days old (fresh within {FRESH_DAYS}).",
                     value=bal.value, display=disp, sources=srcs, age_days=age)
    return _item(req, "PASS", "Cash balance and minimum reserve are recorded.", value=bal.value, display=disp,
                 sources=srcs, age_days=age)


def _capacity(ctx: EvidenceContext, req: Requirement) -> dict:
    cap = ctx.submitted.get("supplier_capacity_per_week") or ctx.capacity
    if cap is None:
        return _item(req, "WARN", "Supplier capacity is not recorded; the order size is not checked against it.")
    return _item(req, "PASS", f"{cap.value:g} units per week.", value=cap.value, display=f"{cap.value:g}/week",
                 source=cap.source)


def _commitments(ctx: EvidenceContext, req: Requirement) -> dict:
    if not ctx.invoices_loaded:
        return _item(req, "WARN", "No invoices loaded, so upcoming payables and receivables are missing from the "
                                  "cash path.")
    ap = -sum(f.amount for f in ctx.flows if f.amount < 0)
    ar = sum(f.amount for f in ctx.flows if f.amount > 0)
    return _item(req, "PASS", f"Open payables {ap:,.0f} and receivables {ar:,.0f} are scheduled by due date.",
                 value=round(ar - ap, 2), display=f"AP {ap:,.0f} / AR {ar:,.0f}",
                 source=Source("computed", f"{len(ctx.flows)} open invoices, net of payments"))


def _price_variation(ctx: EvidenceContext, req: Requirement) -> dict:
    p, n = ctx.promo_weeks, ctx.non_promo_weeks
    if p < 2 or n < 2:
        return _item(req, "FAIL", f"{p} discounted week(s) and {n} full-price week(s); at least 2 of each are "
                                  "needed to compare.", value=p, display=f"{p} promo / {n} regular weeks")
    return _item(req, "PASS", f"{p} discounted and {n} full-price weeks.", value=p,
                 display=f"{p} promo / {n} regular weeks")


def _related(ctx: EvidenceContext, req: Requirement) -> dict:
    sub, comp = ctx.substitute_sku, ctx.complement_sku
    if sub is None and comp is None:
        return _item(req, "WARN", "No substitute or complement recorded, so spillover effects cannot be checked.")
    names = ", ".join(x for x in [f"substitute {sub.value}" if sub else "", f"complement {comp.value}" if comp else ""]
                      if x)
    return _item(req, "PASS" if sub and comp else "WARN",
                 f"Recorded {names}." + ("" if sub and comp else " One of the two is missing."),
                 value=names, source=(sub or comp).source)


CHECKS = {
    "reconciliation": _reconciliation,
    "product_master": _product,
    "demand_history": _demand,
    "on_hand": _on_hand,
    "supplier": _supplier,
    "lead_time": lambda c, r: _declared_or_observed(c, r, "lead_time_days", c.lead_time_declared,
                                                    c.lead_time_observed, c.lead_time_observed_source, "lead time"),
    "payment_terms": lambda c, r: _declared_or_observed(c, r, "payment_terms_days", c.terms_declared,
                                                        c.terms_observed, c.terms_observed_source, "payment terms"),
    "cash_position": _cash,
    "supplier_capacity": _capacity,
    "open_commitments": _commitments,
    "price_variation": _price_variation,
    "related_products": _related,
}


def evaluate(ctx: EvidenceContext) -> tuple[str, list[dict], dict]:
    """Return (readiness_status, items, dimension metrics)."""
    items = [CHECKS[r.key](ctx, r) for r in REQUIREMENTS[ctx.decision_type]]
    if any(i["hard"] and i["status"] == "FAIL" for i in items):
        status = "INSUFFICIENT"
    elif any(i["status"] != "PASS" for i in items):
        status = "CONDITIONAL"
    else:
        status = "READY"
    return status, items, metrics(items)


def metrics(items: list[dict]) -> dict:
    """Per-dimension counts, reported for transparency only (they do not set the status)."""
    total = len(items)
    passed = sum(1 for i in items if i["status"] == "PASS")
    by_dim: dict = {}
    for i in items:
        d = by_dim.setdefault(i["dimension"], {"pass": 0, "warn": 0, "fail": 0})
        d[i["status"].lower()] += 1
    kinds = [s["kind"] for i in items for s in i["sources"]]
    return {
        "items": total, "passed": passed, "warnings": sum(1 for i in items if i["status"] == "WARN"),
        "failed": sum(1 for i in items if i["status"] == "FAIL"),
        "hard_failed": sum(1 for i in items if i["hard"] and i["status"] == "FAIL"),
        "completeness_pct": round(100 * sum(1 for i in items if i["value"] is not None) / total, 1) if total else 0,
        "by_dimension": by_dim,
        "provenance": {k: kinds.count(k) for k in ("declared", "derived", "submitted", "computed") if k in kinds},
    }
