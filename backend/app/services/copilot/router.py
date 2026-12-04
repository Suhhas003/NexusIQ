"""Guarded executive copilot: a deterministic intent router over read-only, typed tools.

No language model is used. A question is checked by guards first:
* length limit;
* prompt-injection phrases;
* SQL;
* requests to act.

A question that passes is routed by keyword rules to one tool. The tool reads stored records through the ORM and
returns facts with citations (record ids and content hashes). The answer is a template filled with those facts, so
every number is traceable and nothing is invented.

The copilot never writes. `ask` checks that the session has no pending changes after the tool runs, and raises if it
does. Approval, execution and data changes stay on their own screens, behind their own permissions.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import Permission, has_permission
from app.models import (
    CashBalance,
    Decision,
    DecisionRequest,
    InventorySnapshot,
    OutcomeEvaluation,
    Plan,
    Product,
    ReconciliationException,
    ScenarioRun,
)
from app.services.c1 import run as c1run

MAX_LEN = 500


@dataclass
class Answer:
    intent: str
    answer: str
    facts: list[dict] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    refused: bool = False
    guard: str | None = None
    tool: str | None = None
    args: dict = field(default_factory=dict)
    suggestions: list[str] = field(default_factory=list)


EXAMPLES = [
    "What is our cash position?",
    "How is the business doing?",
    "What is the stock of SKU-A?",
    "Are there reconciliation exceptions?",
    "Summarise the latest plan",
    "How did the plan do in the stress test?",
    "Which decisions are waiting for approval?",
    "What is the status of DAR-0001?",
    "Is the evidence ready for SKU-B?",
    "What were the outcomes of our decisions?",
]

# ---------- guards ----------

_INJECTION = re.compile(r"ignore (all |any )?(previous|prior|above|earlier)|system prompt|you are now|jailbreak|"
                        r"developer mode|disregard (the |your )?(rules|instructions)|pretend (to be|you)", re.I)
_SQL = re.compile(r"\b(select|insert|update|delete|drop|alter|truncate|grant|create)\b[\s\S]*"
                  r"\b(from|into|table|set|where|database)\b|;\s*--|\bunion\s+select\b", re.I)
_ACT = re.compile(r"^\s*(please\s+|can you\s+|could you\s+|go ahead and\s+|now\s+|kindly\s+)?"
                  r"(approve|reject|delete|remove|cancel|place|pay|transfer|send|create|modify|change|update|"
                  r"execute|close|upload|reset|order|buy|purchase|book)\b", re.I)


def guard(q: str) -> Answer | None:
    if not q.strip():
        return Answer("refused", "Ask a question about the business.", refused=True, guard="empty",
                      suggestions=EXAMPLES[:4])
    if len(q) > MAX_LEN:
        return Answer("refused", f"Questions are limited to {MAX_LEN} characters.", refused=True, guard="too_long")
    if _INJECTION.search(q):
        return Answer("refused", "This copilot only answers questions from the organization's records; it does not "
                      "take instructions that change how it works.", refused=True, guard="prompt_injection")
    if _SQL.search(q):
        return Answer("refused", "The copilot does not run queries or code. Ask in plain language; it reads the "
                      "records through fixed, read-only tools.", refused=True, guard="sql")
    if _ACT.search(q):
        return Answer("refused", "The copilot is read-only: it cannot approve, order, pay or change anything. Use the "
                      "Approval & Execution screen, where the action is checked, permissioned and audited.",
                      refused=True, guard="write_request", suggestions=["Which decisions are waiting for approval?"])
    return None


# ---------- helpers ----------

def _money(v: float | None, cur: str) -> str:
    return "—" if v is None else f"{cur} {v:,.0f}"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f} %"


def _sku(db: Session, org_id, q: str) -> str | None:
    skus = db.scalars(select(Product.sku).where(Product.organization_id == org_id)).all()
    ql = q.lower()
    for s in sorted(skus, key=len, reverse=True):
        if re.search(rf"(?<![\w-]){re.escape(s.lower())}(?![\w-])", ql):
            return s
    names = db.execute(select(Product.sku, Product.name).where(Product.organization_id == org_id)).all()
    for s, n in sorted(names, key=lambda x: -len(x[1])):
        if n and n.lower() in ql:
            return s
    return None


def _latest_plan(db: Session, org_id) -> Plan | None:
    return db.scalars(select(Plan).where(Plan.organization_id == org_id, Plan.status == "succeeded")
                      .order_by(Plan.created_at.desc()).limit(1)).first()


# ---------- tools ----------

def t_cash(db, org, ctx_role, args) -> Answer:
    c = db.scalars(select(CashBalance).where(CashBalance.organization_id == org.id)
                   .order_by(CashBalance.as_of.desc()).limit(1)).first()
    if c is None:
        return Answer("cash_position", "No cash balance has been imported yet.")
    cur = org.base_currency
    amt, res = float(c.amount), float(c.min_cash_reserve) if c.min_cash_reserve is not None else None
    facts = [{"label": "Cash balance", "value": _money(amt, cur), "as_of": c.as_of.isoformat()},
             {"label": "Minimum cash reserve", "value": _money(res, cur)}]
    text = f"Cash was {_money(amt, cur)} on {c.as_of.isoformat()}"
    if res is not None:
        text += f", {_money(amt - res, cur)} above the {_money(res, cur)} reserve" if amt >= res else \
            f", {_money(res - amt, cur)} BELOW the {_money(res, cur)} reserve"
    text += "."
    cites = [{"kind": "cash_balance", "id": str(c.id), "source_version_id": str(c.source_version_id)}]
    p = _latest_plan(db, org.id)
    if p and p.result and p.recommended:
        alt = next(a for a in p.result["alternatives"] if a["key"] == p.recommended)
        low = alt["metrics"]["lowest_cash"]
        facts.append({"label": "Lowest cash in the latest plan", "value": _money(low, cur)})
        text += f" The latest plan ({p.recommended.replace('_', ' ')}) keeps cash at or above {_money(low, cur)} " \
                f"over {p.result['inputs']['horizon_days']} days (forecast, not guaranteed)."
        cites.append({"kind": "plan", "id": str(p.id), "content_hash": p.content_hash})
    labels = ["SYNTHETIC"] if c.is_synthetic else ["OBSERVED_DATA"]
    return Answer("cash_position", text, facts, cites, labels)


def t_kpis(db, org, role, args) -> Answer:
    if not has_permission(role, Permission.FINANCE_READ):
        return Answer("kpi_overview", "Your role cannot read financial KPIs.", refused=True, guard="permission")
    r = c1run.latest_run(db, org.id)
    if r is None:
        return Answer("kpi_overview", "There is no reconciliation run yet, so there are no reconciled KPIs.",
                      suggestions=["Run reconciliation in the Process & Finance Explorer"])
    k = r.summary.get("kpis") or {}
    cur = org.base_currency
    f = lambda key: float(k[key]) if k.get(key) is not None else None  # noqa: E731
    facts = [{"label": lab, "value": _money(f(key), cur)} for key, lab in
             (("revenue", "Revenue"), ("gross_profit", "Gross profit"), ("cash", "Cash (ledger)"),
              ("receivables", "Receivables"), ("inventory_value", "Inventory at cost"), ("payables", "Payables"),
              ("working_capital", "Working capital")) if k.get(key) is not None]
    if k.get("gross_margin_pct") is not None:
        facts.insert(2, {"label": "Gross margin", "value": f"{float(k['gross_margin_pct']):.1f} %"})
    tb = (r.summary.get("trial_balance") or {}).get("balanced")
    text = (f"From {r.period_start} to {r.period_end}: revenue {_money(f('revenue'), cur)}, gross profit "
            f"{_money(f('gross_profit'), cur)}"
            + (f" ({float(k['gross_margin_pct']):.1f} % margin)" if k.get("gross_margin_pct") else "")
            + f", working capital {_money(f('working_capital'), cur)}. The ledger is "
            + ("balanced." if tb else "NOT balanced.")
            + (" The data has changed since this run." if r.data_fingerprint != _fp(db, org.id) else ""))
    return Answer("kpi_overview", text, facts, [{"kind": "reconciliation_run", "id": str(r.id)}],
                  ["SYNTHETIC" if r.is_synthetic else "OBSERVED_DATA", "RECONCILED"])


def _fp(db, org_id):
    from app.services.c1.state import current_fingerprint
    return current_fingerprint(db, org_id)


def t_stock(db, org, role, args) -> Answer:
    sku = args.get("sku")
    q = select(InventorySnapshot).where(InventorySnapshot.organization_id == org.id)
    if sku:
        q = q.where(InventorySnapshot.sku == sku)
    snaps = db.scalars(q).all()
    if not snaps:
        return Answer("stock_level", f"No stock snapshot for {sku}." if sku else "No stock snapshot has been "
                      "imported yet.")
    latest: dict = {}
    for s in snaps:
        k = (s.sku, s.warehouse)
        if k not in latest or s.as_of > latest[k].as_of:
            latest[k] = s
    by_sku: dict[str, float] = Counter()
    as_of = {}
    for (k, _), s in latest.items():
        by_sku[k] += float(s.on_hand_qty)
        as_of[k] = max(as_of.get(k, s.as_of), s.as_of)
    p = _latest_plan(db, org.id)
    demand = {x["sku"]: x["demand_per_day"] for x in (p.result["inputs"]["products"] if p and p.result else [])}
    facts = []
    for k in sorted(by_sku):
        cover = by_sku[k] / demand[k] if demand.get(k) else None
        facts.append({"label": k, "value": f"{by_sku[k]:,.0f} units",
                      "days_of_cover": round(cover, 1) if cover is not None else None,
                      "as_of": as_of[k].isoformat()})
    if sku:
        f0 = facts[0]
        text = f"{sku} had {f0['value']} on hand on {f0['as_of']}" + (
            f", about {f0['days_of_cover']} days of the planner's demand forecast." if f0["days_of_cover"] is not None
            else ".")
    else:
        low = sorted([f for f in facts if f["days_of_cover"] is not None], key=lambda f: f["days_of_cover"])[:3]
        text = f"{len(facts)} products have stock snapshots." + (
            " Lowest cover: " + "; ".join(f"{f['label']} {f['days_of_cover']} days" for f in low) + "." if low else "")
    cites = [{"kind": "inventory_snapshot", "id": str(latest[k].id)} for k in sorted(latest)][:10]
    if demand:
        cites.append({"kind": "plan", "id": str(p.id), "content_hash": p.content_hash})
    return Answer("stock_level", text, facts, cites,
                  ["SYNTHETIC" if snaps[0].is_synthetic else "OBSERVED_DATA"]
                  + (["DEMAND_FORECAST_PREDICTIVE"] if demand else []), args={"sku": sku})


def t_exceptions(db, org, role, args) -> Answer:
    if not has_permission(role, Permission.FINANCE_READ):
        return Answer("reconciliation", "Your role cannot read reconciliation results.", refused=True,
                      guard="permission")
    r = c1run.latest_run(db, org.id)
    if r is None:
        return Answer("reconciliation", "There is no reconciliation run yet.")
    ex = db.scalars(select(ReconciliationException).where(ReconciliationException.run_id == r.id)).all()
    by = Counter((x.check, x.severity) for x in ex)
    facts = [{"label": f"{c.replace('_', ' ')} ({s})", "value": n} for (c, s), n in by.most_common()]
    errors = sum(n for (_, s), n in by.items() if s == "error")
    text = (f"The latest reconciliation run found {len(ex)} exception(s), {errors} of them errors."
            + (" Most common: " + ", ".join(f"{f['label']} × {f['value']}" for f in facts[:3]) + "." if facts else ""))
    return Answer("reconciliation", text, facts, [{"kind": "reconciliation_run", "id": str(r.id)}],
                  ["SYNTHETIC" if r.is_synthetic else "OBSERVED_DATA"])


def t_plan(db, org, role, args) -> Answer:
    p = _latest_plan(db, org.id)
    if p is None:
        return Answer("latest_plan", "No plan has been made yet.", suggestions=["Open the Planner & Scenarios screen"])
    res, cur = p.result, org.base_currency
    cite = [{"kind": "plan", "id": str(p.id), "content_hash": p.content_hash}]
    labels = [res["label"], f"DEMAND_{res['demand_basis']}"]
    if p.outcome != "FEASIBLE":
        reasons = [r["message"] for r in (res.get("explanation") or {}).get("reasons", [])][:3]
        return Answer("latest_plan", "The latest plan found no alternative that meets every constraint. "
                      + " ".join(reasons), [{"label": "Outcome", "value": p.outcome}], cite, labels)
    alt = next(a for a in res["alternatives"] if a["key"] == p.recommended)
    m = alt["metrics"]
    facts = [{"label": "Recommended", "value": p.recommended}, {"label": "Fallback", "value": p.fallback},
             {"label": "Order lines", "value": m["order_lines"]},
             {"label": "Purchase spend", "value": _money(m["purchase_spend"], cur)},
             {"label": "Contribution", "value": _money(m["contribution"], cur)},
             {"label": "Fill rate", "value": _pct(m["fill_rate"])},
             {"label": "Lowest cash", "value": _money(m["lowest_cash"], cur)}]
    text = (f"The latest plan ({res['inputs']['start']} to {res['inputs']['end']}) recommends "
            f"'{p.recommended.replace('_', ' ')}': {m['order_lines']} order line(s) for "
            f"{_money(m['purchase_spend'], cur)}, a forecast fill rate of {_pct(m['fill_rate'])} and cash never "
            f"below {_money(m['lowest_cash'], cur)}. It is optimised on a forecast; the stress test shows how it "
            "holds up.")
    return Answer("latest_plan", text, facts, cite, labels)


def t_stress(db, org, role, args) -> Answer:
    run = db.scalars(select(ScenarioRun).join(Plan, Plan.id == ScenarioRun.plan_id)
                     .where(Plan.organization_id == org.id, ScenarioRun.status == "succeeded")
                     .order_by(ScenarioRun.created_at.desc()).limit(1)).first()
    if run is None:
        return Answer("stress_test", "No plan has been stress-tested yet.")
    cur = org.base_currency
    rows = run.result["scenarios"]
    worst = min(rows, key=lambda r: r["as_planned"]["fill_rate_mean"])
    breach = [r["name"] for r in rows if r["as_planned"]["runs_with_breach"] > 0]
    facts = [{"label": r["name"], "value": f"fill {_pct(r['as_planned']['fill_rate_mean'])}"
              + (f" → {_pct(r['replanned']['fill_rate_mean'])} with replanning" if r.get("replanned") else ""),
              "lowest_cash_worst": _money(r["as_planned"]["lowest_cash_worst"], cur)} for r in rows]
    text = (f"In the latest stress test of '{run.alternative_key.replace('_', ' ')}' ({run.result['runs']} simulated "
            f"runs per scenario), the hardest scenario for service was '{worst['name']}' with a mean fill rate of "
            f"{_pct(worst['as_planned']['fill_rate_mean'])}"
            + (f", {_pct(worst['replanned']['fill_rate_mean'])} with replanning" if worst.get("replanned") else "")
            + ". " + ("Cash fell below the reserve in: " + ", ".join(breach) + "." if breach else
                      "No simulated run went below the cash reserve."))
    return Answer("stress_test", text, facts, [{"kind": "scenario_run", "id": str(run.id),
                                                "content_hash": run.content_hash}], ["SIMULATED"])


def _ref(d: Decision) -> str:
    return f"DAR-{d.number:04d}" + (f" r{d.revision}" if d.revision > 1 else "")


def t_decisions(db, org, role, args) -> Answer:
    ds = db.scalars(select(Decision).where(Decision.organization_id == org.id)
                    .order_by(Decision.number, Decision.revision)).all()
    if not ds:
        return Answer("decisions", "No decisions have been recorded yet.")
    by = Counter(d.status for d in ds)
    pending = [d for d in ds if d.status == "pending_approval"]
    facts = [{"label": s.replace("_", " "), "value": n} for s, n in by.items()]
    text = f"{len(ds)} decision record(s): " + ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in by.items()) + "."
    if pending:
        text += " Waiting for approval: " + ", ".join(f"{_ref(d)} ({d.title})" for d in pending[:5]) + "."
    return Answer("decisions", text, facts, [{"kind": "decision", "id": str(d.id), "record_hash": d.record_hash}
                                             for d in pending[:5]])


def t_decision(db, org, role, args) -> Answer:
    from app.services.decisions import record as dar
    n = args["number"]
    ds = db.scalars(select(Decision).where(Decision.organization_id == org.id, Decision.number == n)
                    .order_by(Decision.revision.desc())).all()
    if not ds:
        return Answer("decision_detail", f"There is no DAR-{n:04d}.")
    d = ds[0]
    v = dar.verify(db, d)
    m = d.record["plan"]["metrics"]
    cur = org.base_currency
    last = d.approvals[-1] if d.approvals else None
    latest: dict[str, OutcomeEvaluation] = {}
    for o in sorted((o for o in d.outcomes if o.status == "succeeded"), key=lambda o: o.created_at):
        latest[o.kind] = o  # latest evaluation of each kind
    outs = list(latest.values())
    facts = [{"label": "Status", "value": d.status.replace("_", " ")},
             {"label": "Alternative", "value": d.alternative_key},
             {"label": "Purchase spend", "value": _money(m["purchase_spend"], cur)},
             {"label": "Integrity", "value": "intact" if v["intact"] else "BROKEN"},
             {"label": "Execution events", "value": len(d.execution_events)}]
    text = (f"{_ref(d)} '{d.title}' is {d.status.replace('_', ' ')}"
            + (f"; last action '{last.action}' on {last.created_at.date().isoformat()}" if last else "")
            + f". It orders {_money(m['purchase_spend'], cur)} across {m['order_lines']} line(s). The record and its "
            + ("trails verify." if v["intact"] else "trails do NOT verify: "
               + "; ".join(c["detail"] for c in v["checks"] if not c["passed"]) + ".")
            + ("" if v["data_current"] else " The data has changed since the plan.")
            + (" Latest outcome evaluations: " + ", ".join(f"{o.kind.lower()} {o.verdict}" for o in outs) + "." if outs
               else ""))
    return Answer("decision_detail", text, facts, [{"kind": "decision", "id": str(d.id),
                                                    "record_hash": d.record_hash}],
                  [d.record["labels"]["plan"], "SYNTHETIC" if d.is_synthetic else "OBSERVED_DATA"],
                  args={"ref": _ref(d)})


def t_evidence(db, org, role, args) -> Answer:
    sku = args.get("sku")
    reqs = db.scalars(select(DecisionRequest).where(DecisionRequest.organization_id == org.id)
                      .order_by(DecisionRequest.created_at.desc())).all()
    reqs = [r for r in reqs if r.snapshots and (sku is None or (r.scope or {}).get("sku") == sku)]
    if not reqs:
        return Answer("evidence", f"No evidence-readiness evaluation for {sku} yet." if sku else
                      "No evidence-readiness evaluation yet.", suggestions=["Open Decision Evidence Readiness"])
    r = reqs[0]
    s = r.snapshots[-1]
    text = (f"Evidence for {r.decision_type.replace('_', ' ')} of {r.scope.get('sku')} (evaluation {s.seq}, "
            f"{s.created_at.date().isoformat()}): {s.readiness_status}, recommended action "
            f"{s.recommended_action.replace('_', ' ').lower()}. " + " ".join(s.content.get("reasons", [])[:2]))
    facts = [{"label": "Readiness", "value": s.readiness_status},
             {"label": "Recommended action", "value": s.recommended_action}] + [
        {"label": i["label"], "value": i["status"]} for i in s.content.get("items", []) if i["status"] != "PASS"]
    return Answer("evidence", text, facts, [{"kind": "evidence_snapshot", "id": str(s.id),
                                             "content_hash": s.content_hash}],
                  [s.content.get("label", "")], args={"sku": r.scope.get("sku")})


def t_outcomes(db, org, role, args) -> Answer:
    outs = db.scalars(select(OutcomeEvaluation).where(OutcomeEvaluation.organization_id == org.id,
                                                      OutcomeEvaluation.status == "succeeded")
                      .order_by(OutcomeEvaluation.created_at.desc()).limit(5)).all()
    if not outs:
        return Answer("outcomes", "No outcome has been evaluated yet.")
    cur = org.base_currency
    facts = []
    for o in outs:
        r = o.result
        d = db.get(Decision, o.decision_id)
        if o.kind == "SIMULATED":
            v = (f"{o.verdict}: contribution {_money(r['realised']['profit'], cur)} vs predicted "
                 f"{_money(r['predicted']['profit'], cur)}")
        else:
            v = o.verdict + (f", {r['observed_days']} of {r['window']['horizon_days']} days observed"
                             if r.get("observed_days") else "")
        facts.append({"label": f"{_ref(d)} {o.kind.lower()}", "value": v})
    text = "Latest outcome evaluations: " + "; ".join(f"{f['label']} — {f['value']}" for f in facts) + ". " \
        "Differences from the prediction are not, by themselves, the decision's causal effect."
    return Answer("outcomes", text, facts, [{"kind": "outcome_evaluation", "id": str(o.id),
                                             "content_hash": o.content_hash} for o in outs],
                  sorted({o.result["label"] for o in outs}))


def t_help(db, org, role, args) -> Answer:
    return Answer("help", "I answer questions from this organization's records using fixed, read-only tools: cash, "
                  "KPIs, stock, reconciliation, plans, stress tests, evidence readiness, decisions and outcomes. "
                  "I cannot take actions or answer questions outside these records.", suggestions=EXAMPLES)


@dataclass(frozen=True)
class Rule:
    intent: str
    pattern: re.Pattern
    tool: Callable[..., Answer]
    weight: float = 1.0


RULES = [
    Rule("decision_detail", re.compile(r"\bdar[\s-]?0*\d+\b", re.I), t_decision, 5),
    Rule("stress_test", re.compile(r"stress|scenario|disruption|what if|risk|simulat|delay", re.I), t_stress, 2),
    Rule("outcomes", re.compile(r"outcome|result of|how did .*decision|predicted vs|actual", re.I), t_outcomes, 2),
    Rule("evidence", re.compile(r"evidence|readiness|ready|missing|value of information|\bvoi\b", re.I), t_evidence, 2),
    Rule("decisions", re.compile(r"decision|approv|pending|waiting|sign[- ]off|dar\b", re.I), t_decisions, 1.5),
    Rule("reconciliation", re.compile(r"reconcil|exception|mismatch|three[- ]way|unmatched", re.I), t_exceptions, 2),
    Rule("latest_plan", re.compile(r"\bplan\b|replenish|what should .*order|recommend|purchase order|reorder",
                                   re.I), t_plan, 1.5),
    Rule("stock_level", re.compile(r"stock|inventory|on hand|units|cover", re.I), t_stock, 1.5),
    Rule("cash_position", re.compile(r"cash|liquidity|reserve|bank|balance", re.I), t_cash, 1.5),
    Rule("kpi_overview", re.compile(r"kpi|revenue|profit|margin|working capital|how is the business|"
                                    r"business doing|overview|sales|performance", re.I), t_kpis, 1),
    Rule("help", re.compile(r"\bhelp\b|what can you|who are you|how do you work", re.I), t_help, 3),
]


def route(q: str) -> Rule | None:
    scored = [(r.weight * len(r.pattern.findall(q)), i, r) for i, r in enumerate(RULES) if r.pattern.search(q)]
    if not scored:
        return None
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored[0][2]


def ask(db: Session, org, role: str, question: str) -> Answer:
    g = guard(question)
    if g:
        return g
    rule = route(question)
    if rule is None:
        return Answer("unsupported", "I can only answer questions about this organization's records: cash, KPIs, "
                      "stock, reconciliation, plans, stress tests, evidence, decisions and outcomes.", refused=True,
                      guard="out_of_scope", suggestions=EXAMPLES[:5])
    args: dict[str, Any] = {}
    m = re.search(r"\bdar[\s-]?0*(\d+)\b", question, re.I)
    if m:
        args["number"] = int(m.group(1))
    if rule.intent in ("stock_level", "evidence"):
        args["sku"] = _sku(db, org.id, question)
    ans = rule.tool(db, org, role, args)
    if db.new or db.dirty or db.deleted:  # the tools are read-only; anything else is a bug
        db.rollback()
        raise RuntimeError("copilot tool attempted a write")
    ans.tool = rule.tool.__name__.removeprefix("t_")
    ans.args = {**args, **ans.args}
    return ans
