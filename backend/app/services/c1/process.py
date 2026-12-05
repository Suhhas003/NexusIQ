"""Process reconstruction over the event log (C1), plus behaviour observed in the committed records.

* Events are ordered deterministically by (timestamp, activity rank, event id).
* PM4Py discovers variants and the directly-follows graph (frequency and performance) per process (P2P, O2C).
* Conformance uses precedence rules of the reference processes below; violations become findings. Common ERP
  names for the same steps (``ALIASES``) are recognised.
* P2P conformance is policy-aware: a case may carry its invoice matching policy (``matching_policy`` in the event
  log), and is then checked against the order that policy requires (``POLICY_PRECEDENCE``), not the single
  reference process. A case without a policy is checked against the reference process.
* Supplier lead times and customer payment behaviour are *observed* from records. They are evidence for later
  phases (e.g. a supplier whose lead time was never declared still has an observed one).
"""

import logging
import statistics
from collections import Counter, defaultdict

from app.services.c1.ledger import Finding
from app.services.c1.state import ZERO, State, money

log = logging.getLogger(__name__)

REFERENCE = {
    "P2P": ["Create Purchase Order", "Record Goods Receipt", "Receive Supplier Invoice", "Pay Supplier Invoice"],
    "O2C": ["Create Sales Order", "Ship Goods", "Issue Sales Invoice", "Receive Customer Payment"],
}
# Names other systems use for the reference steps (SAP-style logs such as BPI Challenge 2019). Conformance and the
# completed-case count use the reference name; discovery keeps the recorded name.
ALIASES = {
    "Create Purchase Order Item": "Create Purchase Order",
    "Record Invoice Receipt": "Receive Supplier Invoice",
    "Clear Invoice": "Pay Supplier Invoice",
    "Create Sales Order Item": "Create Sales Order",
    "Post Goods Issue": "Ship Goods",
    "Create Billing Document": "Issue Sales Invoice",
    "Clear Customer Invoice": "Receive Customer Payment",
}
ACTIVITY_RANK = {a: i for steps in REFERENCE.values() for i, a in enumerate(steps)}
ACTIVITY_RANK.update({a: ACTIVITY_RANK[r] for a, r in ALIASES.items()})
# (earlier, later): `later` must not happen before the first `earlier` in a case.
PRECEDENCE = {
    "P2P": [("Create Purchase Order", "Record Goods Receipt"), ("Record Goods Receipt", "Receive Supplier Invoice"),
            ("Receive Supplier Invoice", "Pay Supplier Invoice")],
    "O2C": [("Create Sales Order", "Ship Goods"), ("Ship Goods", "Issue Sales Invoice"),
            ("Issue Sales Invoice", "Receive Customer Payment")],
}

# Precedence rules per P2P matching policy. Three-way, invoice after GR is the reference process. Three-way, invoice
# before GR allows the invoice to be recorded first but not paid before the goods arrive. Two-way matching has no
# goods receipt. Consignment stock is invoiced in periodic settlements, not per item, so only the receipt is checked.
POLICY_PRECEDENCE = {
    "THREE_WAY_AFTER_GR": PRECEDENCE["P2P"],
    "THREE_WAY_BEFORE_GR": [("Create Purchase Order", "Record Goods Receipt"),
                            ("Create Purchase Order", "Receive Supplier Invoice"),
                            ("Record Goods Receipt", "Pay Supplier Invoice"),
                            ("Receive Supplier Invoice", "Pay Supplier Invoice")],
    "TWO_WAY": [("Create Purchase Order", "Receive Supplier Invoice"),
                ("Receive Supplier Invoice", "Pay Supplier Invoice")],
    "CONSIGNMENT": [("Create Purchase Order", "Record Goods Receipt")],
}


def case_policy(proc: str, events: list) -> str | None:
    """The case's matching policy: the first one recorded on its events (P2P only)."""
    if proc != "P2P":
        return None
    return next((p for e in events if (p := getattr(e, "matching_policy", None))), None)


def rules_for(proc: str, policy: str | None) -> list[tuple[str, str]]:
    return POLICY_PRECEDENCE.get(policy, PRECEDENCE.get(proc, [])) if policy else PRECEDENCE.get(proc, [])


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 2)


def _stats(values: list[float]) -> dict:
    return {"count": len(values), "mean": round(statistics.fmean(values), 2) if values else None,
            "median": _pct(values, 0.5), "p90": _pct(values, 0.9), "min": min(values) if values else None,
            "max": max(values) if values else None}


def ordered_events(s: State) -> list:
    return sorted(s.events, key=lambda e: (e.timestamp, ACTIVITY_RANK.get(e.activity, 99), e.event_id))


def _pm4py_discovery(rows: list[dict]) -> dict:
    """Variants and DFG via PM4Py. Imported lazily (slow import); failures are reported, not hidden."""
    import pandas as pd
    import pm4py

    df = pd.DataFrame(rows)
    df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], utc=True)
    df = pm4py.format_dataframe(df, case_id="case:concept:name", activity_key="concept:name",
                                timestamp_key="time:timestamp")
    variants = pm4py.get_variants(df)
    variant_list = sorted(((list(k), int(v if isinstance(v, int) else len(v))) for k, v in variants.items()),
                          key=lambda x: (-x[1], x[0]))
    dfg, starts, ends = pm4py.discover_dfg(df)
    perf, _, _ = pm4py.discover_performance_dfg(df)
    edges = []
    for (a, b), n in sorted(dfg.items(), key=lambda x: (-x[1], x[0])):
        p = perf.get((a, b), {})
        mean = p.get("mean") if isinstance(p, dict) else p
        edges.append({"from": a, "to": b, "count": int(n),
                      "mean_hours": round(float(mean) / 3600, 2) if mean is not None else None})
    return {"engine": f"pm4py {pm4py.__version__}",
            "variants": [{"activities": v, "cases": n} for v, n in variant_list],
            "dfg": edges, "start_activities": {k: int(v) for k, v in starts.items()},
            "end_activities": {k: int(v) for k, v in ends.items()}}


def mine(s: State) -> tuple[dict, list[Finding]]:
    findings: list[Finding] = []
    by_process: dict = defaultdict(list)
    for e in ordered_events(s):
        by_process[e.process].append(e)
    out: dict = {"event_count": len(s.events), "processes": {}}
    for proc, evs in sorted(by_process.items()):
        cases: dict = defaultdict(list)
        for e in evs:
            cases[e.case_id].append(e)
        durations = [(c[-1].timestamp - c[0].timestamp).total_seconds() / 86400 for c in cases.values()]
        ref = REFERENCE.get(proc)
        complete = sum(1 for c in cases.values() if ref and ALIASES.get(c[-1].activity, c[-1].activity) == ref[-1])
        violations = Counter()
        policies = Counter()
        for case_id, c in sorted(cases.items()):
            first: dict = {}
            for e in c:
                first.setdefault(ALIASES.get(e.activity, e.activity), e.timestamp)
            policy = case_policy(proc, c)
            if proc == "P2P":
                policies[policy or "REFERENCE"] += 1
            for earlier, later in rules_for(proc, policy):
                if later in first and (earlier not in first or first[later] < first[earlier]):
                    violations[(earlier, later, policy)] += 1
                    findings.append(Finding(
                        "process_conformance", "precedence_violation", "warning", "case", case_id,
                        f"{proc} case {case_id}: '{later}' occurs " +
                        (f"before '{earlier}'" if earlier in first else f"without '{earlier}'") +
                        (f" (policy {policy})" if policy else ""),
                        details={"process": proc, "earlier": earlier, "later": later, "policy": policy}))
        info = {
            "cases": len(cases), "events": len(evs), "reference_model": ref,
            "completed_cases": complete,
            "activities": dict(sorted(Counter(e.activity for e in evs).items(), key=lambda x: -x[1])),
            "case_duration_days": _stats(durations),
            "conformance": {"cases_with_violations": len({f.object_key for f in findings
                                                           if f.details.get("process") == proc}),
                            "policies": dict(policies),
                            "violations": [{"earlier": a, "later": b, "policy": pol, "cases": n}
                                           for (a, b, pol), n in violations.items()]},
        }
        rows = [{"case:concept:name": e.case_id, "concept:name": e.activity,
                 "time:timestamp": e.timestamp.isoformat()} for e in evs]
        try:
            info.update(_pm4py_discovery(rows))
        except Exception as exc:  # pragma: no cover - environment dependent
            log.exception("PM4Py discovery failed")
            info["discovery_error"] = f"{type(exc).__name__}: {exc}"
        out["processes"][proc] = info
    return out, findings


def supplier_performance(s: State) -> list[dict]:
    first_receipt: dict = {}
    receipt_count: dict = defaultdict(int)
    received: dict = defaultdict(lambda: ZERO)
    for r in s.receipts:
        d = s.local_date(r.received_at)
        k = r.po_number
        first_receipt[k] = min(first_receipt.get(k, d), d)
        receipt_count[k] += 1
        received[k] += r.received_qty
    ordered: dict = defaultdict(lambda: ZERO)
    for ln in s.po_lines:
        ordered[ln.po_number] += ln.ordered_qty
    out = []
    for sup in s.suppliers:
        pos = [p for p in s.purchase_orders if p.supplier_code == sup.code]
        leads, on_time, partial = [], 0, 0
        for p in pos:
            if p.po_number not in first_receipt:
                continue
            lt = (first_receipt[p.po_number] - p.order_date).days
            leads.append(float(lt))
            if p.promised_date is not None and first_receipt[p.po_number] <= p.promised_date:
                on_time += 1
            if receipt_count[p.po_number] > 1 or received[p.po_number] < ordered[p.po_number]:
                partial += 1
        n = len(leads)
        out.append({
            "supplier": sup.code, "name": sup.name, "purchase_orders": len(pos), "received_orders": n,
            "declared_lead_time_days": sup.lead_time_days, "declared_payment_terms_days": sup.payment_terms_days,
            "declared_capacity_per_week": str(sup.capacity_per_week) if sup.capacity_per_week is not None else None,
            "observed_lead_time_days": _stats(leads),
            "on_time_pct": round(100 * on_time / n, 1) if n else None,
            "partial_delivery_pct": round(100 * partial / n, 1) if n else None,
        })
    return out


def customer_behaviour(s: State) -> list[dict]:
    invoices = {i.invoice_number: i for i in s.invoices if i.invoice_type == "AR"}
    pay_days: dict = defaultdict(list)
    late_days: dict = defaultdict(list)
    for p in s.payments:
        inv = invoices.get(p.invoice_number)
        if inv is None or p.direction != "IN":
            continue
        pay_days[inv.counterparty_code].append(float((p.payment_date - inv.invoice_date).days))
        late_days[inv.counterparty_code].append(float((p.payment_date - inv.due_date).days))
    billed: dict = defaultdict(lambda: ZERO)
    for i in invoices.values():
        billed[i.counterparty_code] += i.amount
    out = []
    for c in s.customers:
        lates = late_days[c.code]
        out.append({
            "customer": c.code, "name": c.name, "segment": c.segment, "terms_days": c.payment_terms_days,
            "invoiced": str(money(billed[c.code])), "paid_invoices": len(pay_days[c.code]),
            "days_to_pay": _stats(pay_days[c.code]), "days_late": _stats(lates),
            "paid_late_pct": round(100 * sum(1 for x in lates if x > 0) / len(lates), 1) if lates else None,
        })
    return out

