"""Turn per-product effect estimates into the business impact of a planned promotion.

For a promotion of ``days`` days at the observed discount depth:
* extra units of the target, lost units of the substitute and extra units of the complement per day;
* incremental gross margin: target margin at the promotional price on promoted volume minus its normal margin on
  baseline volume, plus the substitute's lost margin and the complement's gained margin;
* demand on stock: total units each product needs over the promotion versus the latest on-hand count.

Uncertainty is propagated by Monte Carlo from each effect's 95 % interval (normal approximation, effects treated as
independent - a stated simplification). Margins use the product master's unit cost; on public data that cost is
itself an assumption (see docs/DATASETS.md).
"""

from __future__ import annotations

import numpy as np

DRAWS = 5000


def _se(e: dict) -> float:
    if e.get("ci_low") is None or e.get("ci_high") is None:
        return 0.0
    return max(0.0, (e["ci_high"] - e["ci_low"]) / (2 * 1.96))


def impact(effects: dict[str, dict], baselines: dict[str, float], products: dict[str, dict], roles: dict[str, str],
           discount: float, days: int, on_hand: dict[str, float | None], seed: int = 0) -> dict:
    """effects: role -> chosen estimate dict (ate, ci_low, ci_high); baselines: role -> mean daily units untreated."""
    rng = np.random.default_rng(seed)
    draws = {r: rng.normal(e["ate"], _se(e), DRAWS) for r, e in effects.items()}
    margin = np.zeros(DRAWS)
    lines = []
    for role, sku in roles.items():
        if role not in effects:
            continue
        p = products.get(sku)
        if p is None:
            continue
        price, cost, base = p["unit_price"], p["unit_cost"], baselines[role]
        d = draws[role]
        if role == "target":
            promo_price = price * (1 - discount)
            m = ((promo_price - cost) * np.maximum(base + d, 0) - (price - cost) * base) * days
        else:
            m = (price - cost) * np.maximum(base + d, 0) * days - (price - cost) * base * days
        margin += m
        units_needed = max(0.0, base + effects[role]["ate"]) * days
        oh = on_hand.get(sku)
        lines.append({
            "role": role, "sku": sku, "baseline_per_day": round(base, 3),
            "effect_per_day": round(effects[role]["ate"], 3),
            "effect_pct": round(effects[role]["ate"] / base * 100, 1) if base > 0 else None,
            "units_over_promotion": round(units_needed, 1), "extra_units": round(effects[role]["ate"] * days, 1),
            "on_hand": oh, "stock_sufficient": None if oh is None else bool(oh >= units_needed),
            "margin_change": {"p05": round(float(np.percentile(m, 5)), 2), "p50": round(float(np.median(m)), 2),
                              "p95": round(float(np.percentile(m, 95)), 2)},
        })
    return {
        "days": days, "discount": round(discount, 4), "lines": lines,
        "net_margin_change": {"p05": round(float(np.percentile(margin, 5)), 2),
                              "p50": round(float(np.median(margin)), 2),
                              "p95": round(float(np.percentile(margin, 95)), 2),
                              "prob_positive": round(float((margin > 0).mean()), 3)},
        "method": f"Monte Carlo, {DRAWS} draws from each effect's 95 % interval (normal approximation, independent).",
    }
