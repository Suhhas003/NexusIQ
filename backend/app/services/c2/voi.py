"""Value of information for the inventory replenishment decision (Monte Carlo, scenario-based).

Decision: order quantity Q (placed on the decision date) for one SKU, chosen from a grid.
Uncertain inputs, each sampled per scenario:
  * daily demand            - bootstrapped from the SKU's recent daily sales (not acquirable)
  * supplier lead time L    - fixed if declared or submitted; else resampled from observed lead times; else a broad
                              prior (uniform 3-30 days)
  * supplier payment terms T - same rule; broad prior is one of 0/15/30/45/60 days
  * on-hand stock           - fixed if fresh; 50/50 between the count and the reconciliation roll-forward if
                              disputed; normal noise growing with snapshot age if stale
Utility of Q in a scenario, over the horizon H (days):
    U = margin x units sold - holding cost - goodwill x units short - cash penalty
    holding cost = 24 % a year of purchase cost x unit-days in stock
    goodwill     = 20 % of price per unit of unmet demand (on top of the lost margin)
    cash penalty = 5 x the shortfall below the minimum cash reserve (lowest point of the cash path), where the cash
                   path is the cash balance plus open receivables minus open payables by due date, minus the order's
                   payment at day L + T
Value of information (Howard 1966):
    VOI(x) = E_x[ max_Q E[U | x] ] - max_Q E[U]            net VOI = VOI(x) - acquisition cost C(x)
estimated with cross-fitting (choose Q on one half of the scenarios, score it on the other half, and swap), which
removes the optimistic bias of taking a maximum over noisy averages. All parameters above are planning assumptions of
this prototype; they are returned with every result.
"""

from datetime import date

import numpy as np

from app.services.c2.context import EvidenceContext, unrecorded_days

HORIZON_DAYS = 42
SAMPLES = 2000
SEED = 2026
HOLDING_RATE = 0.24
GOODWILL_SHARE = 0.20
CASH_PENALTY = 5.0
LEAD_PRIOR = (3, 30)
TERMS_PRIOR = (0, 15, 30, 45, 60)
STALE_SD_SHARE = 0.25  # sd of unrecorded stock change = 25 % of expected demand over the snapshot's age
GRID_POINTS = 25
MAX_BINS = 10

ASSUMPTIONS = [
    f"Horizon {HORIZON_DAYS} days; the order is placed on the decision date and arrives after the lead time.",
    "Daily demand is resampled from the SKU's own recent daily sales (no trend or promotion adjustment).",
    f"Holding cost {int(HOLDING_RATE * 100)} % a year of purchase cost; goodwill cost of a stock-out "
    f"{int(GOODWILL_SHARE * 100)} % of price per unit short, on top of the lost margin.",
    "Cash below the minimum reserve is penalised at 5 rupees per rupee short (lowest point of the cash path), so "
    "breaching the reserve is almost never worth it.",
    "Cash path = cash balance + open receivables - open payables on their due dates - this order's payment at "
    "arrival + payment terms. Sales receipts from this SKU are left out, which is conservative.",
    f"Unknown lead time: uniform {LEAD_PRIOR[0]}-{LEAD_PRIOR[1]} days; unknown payment terms: one of "
    f"{', '.join(str(t) for t in TERMS_PRIOR)} days (broad priors, not data).",
    "A stale stock count is reduced by resampled demand for the days after the last recorded activity, plus normal "
    "noise with sd 25 % of expected demand over the snapshot's age; a disputed count "
    "is the snapshot or the reconciliation roll-forward with equal probability.",
    "Acquisition costs and days are planning assumptions of the prototype, not measured values.",
    "Open purchase orders already placed arrive after the same sampled lead time from their order date; their "
    "payments are assumed to be in open payables or outside the horizon.",
]


def _sample_days(rng, n: int, basis: str | None, fixed: float | None, observed: list[float], prior) -> np.ndarray:
    if basis in ("declared", "submitted") and fixed is not None:
        return np.full(n, float(fixed))
    if basis == "observed" and observed:
        return rng.choice(np.asarray(observed, dtype=float), n)
    if basis == "inconsistent" and observed and fixed is not None:
        pick = rng.random(n) < 0.5
        return np.where(pick, float(fixed), rng.choice(np.asarray(observed, dtype=float), n))
    if prior == LEAD_PRIOR:  # uniform range
        return rng.integers(prior[0], prior[1] + 1, n).astype(float)
    return rng.choice(np.asarray(prior, dtype=float), n)  # discrete set


def _bins(x: np.ndarray) -> np.ndarray:
    """Group labels for conditioning on x: exact values if few, else up to MAX_BINS quantile bins."""
    vals = np.unique(x)
    if len(vals) <= MAX_BINS:
        return np.searchsorted(vals, x)
    edges = np.unique(np.quantile(x, np.linspace(0, 1, MAX_BINS + 1)[1:-1]))
    return np.searchsorted(edges, x, side="right")


def _crossfit_value(U: np.ndarray, groups: np.ndarray | None) -> tuple[float, np.ndarray]:
    """Expected utility when Q may depend on the group (None = one group), cross-fitted over two halves."""
    n = U.shape[1]
    idx = np.arange(n)
    halves = (idx % 2 == 0, idx % 2 == 1)
    g = np.zeros(n, dtype=int) if groups is None else groups
    total = 0.0
    chosen = {}
    fallback = [int(np.argmax(U[:, h].mean(axis=1))) for h in halves]
    for k, (fit, score) in enumerate((halves, halves[::-1])):
        for label in np.unique(g):
            m_fit, m_score = fit & (g == label), score & (g == label)
            if not m_score.any():
                continue
            a = int(np.argmax(U[:, m_fit].mean(axis=1))) if m_fit.any() else fallback[k]
            chosen.setdefault(int(label), a)
            total += U[a, m_score].sum()
    return float(total / n), np.array(list(chosen.values()))


def run(ctx: EvidenceContext, items: dict[str, dict], *, horizon: int = HORIZON_DAYS, samples: int = SAMPLES,
        seed: int = SEED) -> dict:
    """Run the replenishment model. ``items`` maps requirement key -> gate item (for each value's basis)."""
    why = _cannot_run(ctx, items)
    if why:
        return {"model_ran": False, "reason": why, "assumptions": ASSUMPTIONS}
    rng = np.random.default_rng(seed)
    n, H = samples, horizon
    price = ctx.unit_price.value
    cost = ctx.purchase_cost.value if ctx.purchase_cost else ctx.unit_cost.value
    margin = price - cost
    hist = np.asarray(ctx.daily_demand, dtype=float)
    mu = float(hist.mean())

    lt, pt, oh = items["lead_time"], items["payment_terms"], items["on_hand"]
    L = np.clip(np.rint(_sample_days(rng, n, lt["basis"], lt["value"], ctx.lead_time_observed, LEAD_PRIOR)), 0, None)
    T = np.clip(np.rint(_sample_days(rng, n, pt["basis"], pt["value"], ctx.terms_observed, TERMS_PRIOR)), 0, None)
    if oh["basis"] == "disputed":
        I0 = np.where(rng.random(n) < 0.5, ctx.on_hand.value, ctx.on_hand_alternative.value)
    elif oh["basis"] == "stale":
        gap = unrecorded_days(ctx)  # sales after the last recorded activity are not in the data
        used = rng.choice(hist, (n, gap)).sum(axis=1) if gap else np.zeros(n)
        sd = max(STALE_SD_SHARE * mu * (oh["age_days"] or 0), 1.0)
        I0 = np.clip(np.rint(ctx.on_hand.value - used + rng.normal(0, sd, n)), 0, None)
    else:
        I0 = np.full(n, float(oh["value"]))
    D = rng.choice(hist, (n, H))

    # pipeline arrivals (open POs) by sampled lead time
    arrive_pipe = np.zeros((n, H))
    for p in ctx.pipeline:
        od = date.fromisoformat(p["order_date"])
        day = np.clip((od - ctx.as_of).days + L, 0, None).astype(int)
        mask = day < H
        arrive_pipe[np.nonzero(mask)[0], day[mask]] += p["qty"]

    q_max = max(10.0, mu * H * 1.3)
    Q = np.unique(np.rint(np.linspace(0, q_max, GRID_POINTS)))
    A = len(Q)
    inv = np.broadcast_to(I0, (A, n)).copy()
    sold = np.zeros((A, n))
    lost = np.zeros((A, n))
    inv_days = np.zeros((A, n))
    for t in range(H):
        inv += arrive_pipe[:, t] + Q[:, None] * (L == t)[None, :]
        s = np.minimum(inv, D[:, t])
        inv -= s
        sold += s
        lost += D[:, t] - s
        inv_days += inv

    # cash path
    base = np.full(H, ctx.cash.value if not ctx.submitted.get("cash_balance")
                   else ctx.submitted["cash_balance"].value)
    for f in ctx.flows:
        k = (f.day - ctx.as_of).days
        if k < H:
            base[max(k, 0):] += f.amount
    reserve = (ctx.submitted.get("min_cash_reserve") or ctx.min_cash).value
    prefix_min = np.minimum.accumulate(base)
    suffix_min = np.minimum.accumulate(base[::-1])[::-1]
    pay_day = (L + T).astype(int)
    paid_in_h = pay_day < H
    before = np.where(pay_day > 0, prefix_min[np.clip(pay_day - 1, 0, H - 1)], np.inf)
    after = np.where(paid_in_h, suffix_min[np.clip(pay_day, 0, H - 1)], np.inf)
    low = np.minimum(before[None, :], after[None, :] - Q[:, None] * cost * paid_in_h[None, :])
    breach = np.clip(reserve - low, 0, None)

    U = (margin * sold - HOLDING_RATE / 365 * cost * inv_days - GOODWILL_SHARE * price * lost
         - CASH_PENALTY * breach)

    eu0, _ = _crossfit_value(U, None)
    mean_u = U.mean(axis=1)
    best = int(np.argmax(mean_u))
    p10 = np.percentile(U, 10, axis=1)
    robust = int(np.flatnonzero(p10 >= p10.max() - 1e-9)[0])

    uncertain = {"lead_time": L, "payment_terms": T, "on_hand": I0}
    voi_rows = []
    labels: list[np.ndarray] = []
    for key, x in uncertain.items():
        it = items[key]
        if it["basis"] in ("declared", "submitted", None) or np.ptp(x) == 0:
            continue
        g = _bins(x)
        labels.append(g)
        eu, chosen = _crossfit_value(U, g)
        voi = float(max(eu - eu0, 0.0))
        cost_x = it["acquisition"]["cost"] if it["acquisition"] else 0.0
        voi_rows.append({
            "key": key, "label": it["label"], "basis": it["basis"], "voi": round(voi, 2), "cost": cost_x,
            "net_voi": round(voi - cost_x, 2), "days": it["acquisition"]["days"] if it["acquisition"] else None,
            "action": it["acquisition"]["action"] if it["acquisition"] else None,
            "decision_varies": bool(len(np.unique(chosen)) > 1),
            "order_range": [float(Q[chosen].min()), float(Q[chosen].max())],
            "prior": {"min": float(x.min()), "median": float(np.median(x)), "max": float(x.max())},
        })
    voi_rows.sort(key=lambda r: r["net_voi"], reverse=True)
    joint = None
    if len(labels) > 1:
        combo = np.unique(np.stack(labels, axis=1), axis=0, return_inverse=True)[1].ravel()
        eu, _ = _crossfit_value(U, combo)
        joint = {"voi": round(float(max(eu - eu0, 0.0)), 2),
                 "cost": sum(r["cost"] for r in voi_rows)}

    def alt(i: int, name: str) -> dict:
        return {"name": name, "order_qty": float(Q[i]), "order_value": round(float(Q[i]) * cost, 2),
                "expected_utility": round(float(mean_u[i]), 2), "p10_utility": round(float(p10[i]), 2),
                "stockout_prob": round(float((lost[i] > 0).mean()), 3),
                "expected_units_short": round(float(lost[i].mean()), 1),
                "cash_breach_prob": round(float((breach[i] > 0).mean()), 3),
                "expected_end_stock": round(float(inv[i].mean()), 1)}

    alternatives = [alt(best, "Expected-best"), alt(robust, "Robust (best worst-decile)")]
    if Q[0] == 0 and best != 0 and robust != 0:
        alternatives.append(alt(0, "Do not order now"))
    if robust == best:
        alternatives[0]["name"] = "Expected-best and robust"
        alternatives.pop(1)
    return {
        "model_ran": True, "model_version": "c2-replenishment-mc-1",
        "parameters": {"horizon_days": H, "samples": n, "seed": seed, "grid": [float(q) for q in Q]},
        "inputs": {"price": price, "purchase_cost": cost, "margin": round(margin, 2),
                   "mean_daily_demand": round(mu, 2), "cash_reserve": reserve,
                   "lead_time": {"basis": lt["basis"], "min": float(L.min()), "median": float(np.median(L)),
                                 "max": float(L.max())},
                   "payment_terms": {"basis": pt["basis"], "min": float(T.min()), "median": float(np.median(T)),
                                     "max": float(T.max())},
                   "on_hand": {"basis": oh["basis"], "min": float(I0.min()), "median": float(np.median(I0)),
                               "max": float(I0.max())},
                   "pipeline_qty": sum(p["qty"] for p in ctx.pipeline),
                   "cash_path_low_without_order": round(float(base.min()), 2)},
        "expected_utility_now": round(eu0, 2),
        "voi": voi_rows, "joint_voi": joint,
        "alternatives": alternatives,
        "assumptions": ASSUMPTIONS,
    }


def _cannot_run(ctx: EvidenceContext, items: dict[str, dict]) -> str | None:
    if ctx.unit_price is None or (ctx.purchase_cost is None and ctx.unit_cost is None):
        return "No unit cost and price for the SKU."
    if not ctx.daily_demand or sum(ctx.daily_demand) == 0:
        return "No demand history to sample from."
    if ctx.on_hand is None and "on_hand_qty" not in ctx.submitted:
        return "No stock position to start from."
    if items["on_hand"]["basis"] == "disputed" and ctx.on_hand_alternative is None:
        return "Disputed stock without an alternative value."
    if (ctx.cash is None and "cash_balance" not in ctx.submitted) or \
            (ctx.min_cash is None and "min_cash_reserve" not in ctx.submitted):
        return "No cash balance or minimum reserve, so cash safety cannot be scored."
    return None
