"""E1 Data-missingness stress.

Controlled variation: the probability that supplier lead time, payment terms and the stock count are missing or
degraded (observed-only lead times/terms, a stale stock count, or nothing at all). Question: does C2 evidence
readiness with value of information (VOI) reduce poor replenishment decisions, at what information cost, and when
does it abstain? The ablation "no decision-specific evidence acquisition" fills gaps with fixed defaults and
optimises on point values.

Each case has a known true lead time, payment terms, stock and demand rate. Every policy's order quantity is scored
on the truth with the same utility as the C2 model (margin on units sold − holding cost − goodwill on units short −
5 × shortfall below the cash reserve), with 2,000 demand paths.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from app.services.c2 import engine as c2
from app.services.c2 import voi
from app.services.c2.context import EvidenceContext, Fact, Flow, Source
from app.services.c2.requirements import REQUIREMENTS
from research.common import Experiment, ci, rate, summary

AS_OF = date(2027, 3, 1)
H = voi.HORIZON_DAYS
DEFAULT_LEAD, DEFAULT_TERMS = 7, 30  # what the ablation assumes when a value is missing
POOR_SHARE = 0.10  # a decision is poor if it loses more than 10 % of the best achievable utility (or breaches cash)


def _src(kind: str, detail: str) -> Source:
    return Source(kind, detail)


def make_case(seed: int, miss: float) -> tuple[EvidenceContext, dict]:
    rng = np.random.default_rng([seed, 101])
    mu = float(rng.uniform(5, 30))
    price = float(rng.uniform(80, 300))
    cost = round(price * float(rng.uniform(0.5, 0.75)), 2)
    lead = int(rng.integers(2, 26))
    terms = int(rng.choice([0, 15, 30, 45, 60]))
    stock = float(np.rint(mu * rng.uniform(0, 25)))
    reserve = round(mu * H * cost * 0.5, -2)
    cash = round(reserve + mu * H * cost * float(rng.uniform(0.3, 1.6)), -2)
    flows = [Flow(AS_OF + timedelta(days=int(rng.integers(1, 30))), -round(mu * 10 * cost * float(rng.uniform(0, 2)),
                                                                            2), "AP-1"),
             Flow(AS_OF + timedelta(days=int(rng.integers(5, 40))), round(mu * 8 * cost, 2), "AR-1")]
    hist = rng.poisson(mu, 56).astype(float).tolist()
    truth = {"mu": mu, "lead": lead, "terms": terms, "stock": stock, "price": price, "cost": cost, "cash": cash,
             "reserve": reserve, "flows": [(f.day, f.amount) for f in flows], "hist_mean": float(np.mean(hist))}

    ctx = EvidenceContext(decision_type="inventory_replenishment", sku="P1", as_of=AS_OF, is_synthetic=True,
                          data_fingerprint=f"e1-{seed}", reconciliation_run_id="run", reconciliation_stale=False,
                          product_exists=True, history_weeks=12.0)
    s = _src("declared", "synthetic master")
    ctx.unit_cost = Fact(cost, s)
    ctx.unit_price = Fact(price, s)
    ctx.purchase_cost = Fact(cost, s)
    ctx.daily_demand = hist
    ctx.demand_window_end = AS_OF - timedelta(days=1)
    ctx.supplier_code = Fact("S1", s)
    ctx.capacity = Fact(1e9, s)
    ctx.cash = Fact(cash, s, AS_OF)
    ctx.min_cash = Fact(reserve, s, AS_OF)
    ctx.flows = flows
    ctx.invoices_loaded = True
    state = {}
    # lead time and payment terms: declared, observed only (noisy), or missing
    for key, true in (("lead", lead), ("terms", terms)):
        u = rng.random()
        if u >= miss:
            state[key] = "declared"
            fact = Fact(float(true), _src("declared", "supplier master"))
            setattr(ctx, "lead_time_declared" if key == "lead" else "terms_declared", fact)
        elif rng.random() < 0.5:
            state[key] = "observed"
            obs = np.clip(np.rint(true + rng.normal(0, max(2.0, 0.25 * true), 4)), 0, None).tolist()
            setattr(ctx, "lead_time_observed" if key == "lead" else "terms_observed", obs)
            setattr(ctx, "lead_time_observed_source" if key == "lead" else "terms_observed_source",
                    _src("derived", "past purchase orders"))
        else:
            state[key] = "missing"
    # stock: fresh count, stale count (20 days old, no movements recorded since), or no count
    if rng.random() >= miss:
        state["stock"] = "fresh"
        ctx.on_hand = Fact(stock, s, AS_OF)
        ctx.data_end = AS_OF - timedelta(days=1)
    elif rng.random() < 0.5:
        state["stock"] = "stale"
        age = 20
        sold = float(rng.poisson(mu * age))
        ctx.on_hand = Fact(stock + sold, _src("declared", "stock count"), AS_OF - timedelta(days=age))
        ctx.data_end = AS_OF - timedelta(days=age + 1)
    else:
        state["stock"] = "missing"
        ctx.data_end = AS_OF - timedelta(days=1)
    truth["state"] = state
    return ctx, truth


def grid(truth: dict) -> np.ndarray:
    q_max = max(10.0, truth["hist_mean"] * H * 1.3)
    return np.unique(np.rint(np.linspace(0, q_max, voi.GRID_POINTS)))


def utility(Q: np.ndarray, *, lead, terms, stock, mu, price, cost, cash, reserve, flows, n=2000, seed=0,
            demand=None) -> tuple[np.ndarray, np.ndarray]:
    """Expected utility of each order quantity for fixed lead time, terms and stock (the C2 utility), and the
    probability of breaching the cash reserve."""
    rng = np.random.default_rng(seed)
    D = demand if demand is not None else rng.poisson(mu, (n, H)).astype(float)
    n = D.shape[0]
    Q = np.asarray(Q, dtype=float)
    inv = np.full((len(Q), n), float(stock))
    sold = np.zeros_like(inv)
    lost = np.zeros_like(inv)
    inv_days = np.zeros_like(inv)
    for t in range(H):
        if t == lead:
            inv += Q[:, None]
        s = np.minimum(inv, D[:, t])
        inv -= s
        sold += s
        lost += D[:, t] - s
        inv_days += inv
    base = np.full(H, float(cash))
    for d, amt in flows:
        k = (d - AS_OF).days
        if k < H:
            base[max(k, 0):] += amt
    pay = int(lead + terms)
    low = np.full(len(Q), base.min())
    if pay < H:
        low = np.minimum(base[:pay].min() if pay > 0 else np.inf, base[pay:].min() - Q * cost)
    breach = np.clip(reserve - low, 0, None)
    U = (price - cost) * sold - voi.HOLDING_RATE / 365 * cost * inv_days - voi.GOODWILL_SHARE * price * lost
    return U.mean(axis=1) - voi.CASH_PENALTY * breach, breach > 0


def true_scores(truth: dict, Q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return utility(Q, lead=truth["lead"], terms=truth["terms"], stock=truth["stock"], mu=truth["mu"],
                   price=truth["price"], cost=truth["cost"], cash=truth["cash"], reserve=truth["reserve"],
                   flows=truth["flows"], seed=7)


def nexusiq(ctx: EvidenceContext, truth: dict) -> dict:
    """C2 loop: evaluate; when information is requested, the supplier/stock count returns the true value."""
    spent, rounds, asked = 0.0, 0, []
    res = c2.evaluate(ctx)
    while res["recommended_action"] == "REQUEST_INFORMATION" and rounds < 2:
        rounds += 1
        for r in res["requests"]:
            spent += r["cost"] or 0.0
            asked.append(r["key"])
            val = {"lead_time": ("lead_time_days", truth["lead"]), "payment_terms": ("payment_terms_days",
                                                                                     truth["terms"]),
                   "on_hand": ("on_hand_qty", truth["stock"])}.get(r["key"])
            if val:
                ctx.submitted[val[0]] = Fact(float(val[1]), _src("submitted", "confirmed for this decision"), AS_OF)
        res = c2.evaluate(ctx)
    action = res["recommended_action"]
    q = None
    if action in ("PROCEED", "CONSERVATIVE_ALTERNATIVES") and res["model"] and res["model"].get("model_ran"):
        alts = res["model"]["alternatives"]
        pick = alts[0]  # expected-best
        if action == "CONSERVATIVE_ALTERNATIVES":  # the screen leads with the robust order in this case
            pick = next((a for a in alts if "Robust" in a["name"]), alts[0])
        q = pick["order_qty"]
    return {"action": action, "readiness": res["readiness_status"], "q": q, "info_cost": spent, "rounds": rounds,
            "asked": asked}


def imputed(ctx: EvidenceContext, truth: dict, Q: np.ndarray) -> float:
    """Ablation: no evidence engine. Missing values take fixed defaults, observed values their median, a stale
    count is used as is; then optimise on those point values."""
    lead = ctx.lead_time_declared.value if ctx.lead_time_declared else (
        float(np.median(ctx.lead_time_observed)) if ctx.lead_time_observed else DEFAULT_LEAD)
    terms = ctx.terms_declared.value if ctx.terms_declared else (
        float(np.median(ctx.terms_observed)) if ctx.terms_observed else DEFAULT_TERMS)
    stock = ctx.on_hand.value if ctx.on_hand else 0.0
    rng = np.random.default_rng(3)
    D = rng.choice(np.asarray(ctx.daily_demand), (2000, H))
    u, _ = utility(Q, lead=int(lead), terms=int(terms), stock=stock, mu=None, price=truth["price"],
                   cost=truth["cost"], cash=truth["cash"], reserve=truth["reserve"], flows=truth["flows"], demand=D)
    return float(Q[int(np.argmax(u))])


def run(scale: str = "full", out_dir=None) -> dict:
    levels = [0.0, 0.25, 0.5, 0.75, 1.0] if scale == "full" else [0.0, 1.0]
    cases = 60 if scale == "full" else 3
    acquire_all_cost = sum(r.cost for r in REQUIREMENTS["inventory_replenishment"]
                           if r.key in ("lead_time", "payment_terms", "on_hand"))
    ex = Experiment("E1", "Data-missingness stress",
                    "Does evidence readiness with value of information reduce poor decisions, and when does it "
                    "abstain?",
                    {"missingness_levels": levels, "cases_per_level": cases, "horizon_days": H,
                     "voi_threshold": c2.VOI_THRESHOLD, "deadline_days": c2.DEADLINE_DAYS,
                     "ablation_defaults": {"lead_time": DEFAULT_LEAD, "payment_terms": DEFAULT_TERMS, "stock": 0},
                     "poor_decision": f"regret above {POOR_SHARE:.0%} of the best utility, or a reserve breach",
                     "acquire_all_cost": acquire_all_cost})
    out = []
    for m in levels:
        for i in range(cases):
            seed = int(m * 1000) + i
            ctx, truth = make_case(seed, m)
            Q = grid(truth)
            u, br = true_scores(truth, Q)
            best = float(u.max())
            nx = nexusiq(ctx, truth)
            q_ab = imputed(make_case(seed, m)[0], truth, Q)

            def judge(q):
                if q is None:
                    return None
                uq, bq = true_scores(truth, np.array([q]))
                reg = best - float(uq[0])
                return {"q": q, "regret": reg, "breach": bool(bq[0]),
                        "poor": bool(bq[0]) or reg > POOR_SHARE * max(abs(best), 1.0)}

            out.append({"miss": m, "seed": seed, "state": truth["state"], "best_utility": best,
                        "nexusiq": {**nx, **(judge(nx["q"]) or {})}, "ablation": judge(q_ab),
                        "acquire_all": {**judge(float(Q[int(np.argmax(u))])), "info_cost": acquire_all_cost}})
    ex.raw["cases"] = out

    rows = []
    for m in levels:
        cs = [c for c in out if c["miss"] == m]
        dec = [c for c in cs if c["nexusiq"].get("q") is not None]
        rows.append([f"{m:.0%}", len(cs),
                     ci(rate([c["ablation"]["poor"] for c in cs]), 0, pct=True),
                     ci(rate([c["nexusiq"]["poor"] for c in dec]), 0, pct=True),
                     ci(summary([c["ablation"]["regret"] for c in cs]), 0),
                     ci(summary([c["nexusiq"]["regret"] + c["nexusiq"]["info_cost"] for c in dec]), 0),
                     ci(summary([c["nexusiq"]["info_cost"] for c in cs]), 0),
                     f"{sum(c['nexusiq']['action'] == 'ABSTAIN' for c in cs)}"])
    ex.table("Poor decisions and regret by missingness level",
             ["Missing share", "Cases", "Poor: no evidence engine", "Poor: NexusIQ C2", "Regret: no evidence engine",
              "Regret + info cost: NexusIQ C2", "Info cost: NexusIQ C2", "Abstained"], rows,
             f"Acquiring every uncertain item regardless of value costs {acquire_all_cost:,.0f} per decision and "
             "reaches zero regret by construction (the truth is revealed).")

    rows = []
    for act in ("PROCEED", "CONSERVATIVE_ALTERNATIVES", "REQUEST_INFORMATION", "ABSTAIN"):
        first = [c for c in out if c["nexusiq"]["rounds"] == 0 and c["nexusiq"]["action"] == act]
        rows.append([act, len(first)])
    asked = [c for c in out if c["nexusiq"]["rounds"] > 0]
    rows.append(["requested information first, then decided", len(asked)])
    ex.table("NexusIQ C2 actions over all cases", ["Action (without asking)", "Cases"], rows)

    def basis_rows(key):
        rs = []
        for st in ("declared", "observed", "missing") if key != "stock" else ("fresh", "stale", "missing"):
            cs = [c for c in out if c["state"][key] == st]
            rs.append([f"{key}: {st}", len(cs), ci(rate([key_asked(c, key) for c in cs]), 0, pct=True)])
        return rs

    def key_asked(c, key):
        k = {"lead": "lead_time", "terms": "payment_terms", "stock": "on_hand"}[key]
        return k in c["nexusiq"]["asked"]

    ex.table("When does C2 ask? Share of cases where each item was requested, by its evidence state",
             ["Item state", "Cases", "Requested"], basis_rows("lead") + basis_rows("terms") + basis_rows("stock"))

    poor_ab = rate([c["ablation"]["poor"] for c in out])
    poor_nx = rate([c["nexusiq"]["poor"] for c in out if c["nexusiq"].get("q") is not None])
    cost_nx = summary([c["nexusiq"]["info_cost"] for c in out])
    ex.findings += [
        f"Poor decisions over all cases: {poor_ab['k']}/{poor_ab['n']} without the evidence engine vs "
        f"{poor_nx['k']}/{poor_nx['n']} with C2.",
        f"C2 spent {cost_nx['mean']:,.0f} on information per decision on average, against {acquire_all_cost:,.0f} "
        "for confirming every uncertain item.",
        f"C2 abstained in {sum(c['nexusiq']['action'] == 'ABSTAIN' for c in out)} case(s): with acquirable items and a "
        f"{c2.DEADLINE_DAYS}-day deadline, missing evidence leads to requests rather than abstention.",
    ]
    ex.limitations += [
        "Supplier answers and stock counts return the exact truth when requested; real confirmations can be wrong.",
        "The truth scorer uses the same utility definition as the C2 model, so the comparison measures information "
        "handling, not model misspecification (demand is Poisson at a fixed rate in truth, bootstrapped in the "
        "model).",
        "Ablation defaults (7-day lead time, 30-day terms, zero stock when unknown) are one plausible choice; other "
        "defaults would give different ablation numbers.",
    ]
    return ex.finish(out_dir)
