"""Effect estimators for a binary intervention on one outcome.

* naive    : difference in mean outcome between treated and untreated units (not causal; a baseline that shows the
             size of the confounding bias).
* backdoor : DoWhy backdoor adjustment with linear regression on the declared confounders.
* dml      : EconML LinearDML (double machine learning), cross-fitted. With at least 500 units: gradient-boosted
             nuisance models, confounders also as effect modifiers, effect averaged over units (ATE). Below that:
             linear nuisance models and a constant effect, because flexible models overfit small samples.

Each returns the ATE in outcome units with a 95 % interval. DoWhy refuters test the backdoor estimate:
placebo treatment (effect should vanish), random common cause and data subset (estimate should not move).
"""

from __future__ import annotations

import logging
import warnings
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)
ESTIMATORS = ("naive", "backdoor", "dml")


@dataclass
class Estimate:
    estimator: str
    ate: float
    ci_low: float | None
    ci_high: float | None
    n: int
    n_treated: int
    method: str
    refutations: list[dict] = field(default_factory=list)
    note: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def naive(df: pd.DataFrame, t: str, y: str) -> Estimate:
    a, b = df.loc[df[t] == 1, y], df.loc[df[t] == 0, y]
    diff = float(a.mean() - b.mean())
    se = float(np.sqrt(a.var(ddof=1) / max(len(a), 1) + b.var(ddof=1) / max(len(b), 1)))
    return Estimate("naive", diff, diff - 1.96 * se, diff + 1.96 * se, len(df), len(a),
                    "Difference in means (Welch standard error). Ignores confounding.")


def _quiet():
    warnings.filterwarnings("ignore")
    for name in ("dowhy", "econml", "sklearn"):
        logging.getLogger(name).setLevel(logging.ERROR)
    # DoWhy logs an ERROR when the optional pygraphviz is absent; graphs are parsed without it.
    logging.getLogger("dowhy.causal_graph").setLevel(logging.CRITICAL)


def backdoor(df: pd.DataFrame, t: str, y: str, confounders: list[str], refute: bool = True,
             refute_sims: int = 20, seed: int = 0) -> Estimate:
    _quiet()
    from dowhy import CausalModel

    from app.services.causal.scm import dag_dot

    data = df[[t, y, *confounders]].copy()
    data[t] = data[t].astype(bool)
    model = CausalModel(data=data, treatment=t, outcome=y, graph=dag_dot(t, y, confounders))
    estimand = model.identify_effect(proceed_when_unidentifiable=True)
    est = model.estimate_effect(estimand, method_name="backdoor.linear_regression", confidence_intervals=True,
                                test_significance=False)
    lo = hi = None
    try:
        ci = np.asarray(est.get_confidence_intervals()).ravel()
        lo, hi = float(ci[0]), float(ci[1])
    except Exception:  # pragma: no cover - CI unavailable for this estimator/version
        log.warning("backdoor CI unavailable")
    out = Estimate("backdoor", float(est.value), lo, hi, len(df), int(df[t].sum()),
                   f"DoWhy backdoor adjustment, linear regression on {', '.join(confounders) or 'no confounders'}.")
    if refute:
        out.refutations = refutations(model, estimand, est, refute_sims, seed)
    return out


def refutations(model, estimand, est, sims: int, seed: int) -> list[dict]:
    rows = []
    specs = [
        ("placebo_treatment", "placebo_treatment_refuter", {"placebo_type": "permute"},
         "Treatment replaced by a random permutation; the effect should fall to about zero."),
        ("random_common_cause", "random_common_cause", {},
         "An independent random confounder is added; the estimate should not move."),
        ("data_subset", "data_subset_refuter", {"subset_fraction": 0.8},
         "Re-estimated on random 80 % subsets; the estimate should not move."),
    ]
    for key, method, kw, meaning in specs:
        try:
            r = model.refute_estimate(estimand, est, method_name=method, num_simulations=sims, random_seed=seed,
                                      **kw)
            new = float(np.ravel(r.new_effect)[0])
            p = r.refutation_result.get("p_value") if isinstance(r.refutation_result, dict) else None
            p = None if p is None else float(np.ravel(p)[0])
            orig = float(est.value)
            if key == "placebo_treatment":
                passed = abs(new) <= max(0.1 * abs(orig), 1e-9) or (p is not None and p > 0.05)
            else:
                passed = abs(new - orig) <= 0.1 * max(abs(orig), 1e-9) or (p is not None and p > 0.05)
            rows.append({"test": key, "original": orig, "new_effect": new, "p_value": p, "passed": bool(passed),
                         "meaning": meaning})
        except Exception as e:  # report, never hide
            rows.append({"test": key, "error": f"{type(e).__name__}: {e}"[:300], "passed": None, "meaning": meaning})
    return rows


SMALL_SAMPLE = 500  # below this many units DML uses linear nuisance models and a constant effect


def dml(df: pd.DataFrame, t: str, y: str, confounders: list[str], seed: int = 0) -> Estimate:
    _quiet()
    from econml.dml import LinearDML
    from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression, RidgeCV

    if not confounders:
        raise ValueError("DML needs at least one confounder")
    n = len(df)
    folds = 3 if n >= 60 else 2
    W = df[confounders].to_numpy(dtype=float)
    Y, T = df[y].to_numpy(dtype=float), df[t].to_numpy(dtype=int)
    if n >= SMALL_SAMPLE:
        est = LinearDML(
            model_y=GradientBoostingRegressor(n_estimators=150, max_depth=3, learning_rate=0.05, random_state=seed),
            model_t=GradientBoostingClassifier(n_estimators=150, max_depth=3, learning_rate=0.05, random_state=seed),
            discrete_treatment=True, cv=folds, random_state=seed)
        # Confounders are also effect modifiers (linear CATE); averaging the CATE over the sample targets the ATE
        # rather than the overlap-weighted effect a constant-effect model returns.
        est.fit(Y, T, X=W)
        ate = float(np.ravel(est.ate(W))[0])
        lo, hi = (float(np.ravel(v)[0]) for v in est.ate_interval(W, alpha=0.05))
        method = (f"EconML LinearDML, gradient-boosted outcome and propensity models, {folds}-fold cross-fitting, "
                  "effect averaged over units (ATE).")
    else:
        est = LinearDML(model_y=RidgeCV(alphas=(0.1, 1.0, 10.0)), model_t=LogisticRegression(max_iter=2000),
                        discrete_treatment=True, cv=folds, random_state=seed)
        est.fit(Y, T, X=None, W=W)
        ate = float(np.ravel(est.effect())[0])
        lo, hi = (float(np.ravel(v)[0]) for v in est.effect_interval(alpha=0.05))
        method = (f"EconML LinearDML with linear nuisance models and a constant effect ({n} units < {SMALL_SAMPLE}; "
                  f"flexible models overfit small samples), {folds}-fold cross-fitting.")
    return Estimate("dml", ate, lo, hi, n, int(T.sum()), method)


def overlap(df: pd.DataFrame, t: str, confounders: list[str]) -> dict:
    """Propensity overlap: share of units whose estimated promotion probability lies in [0.05, 0.95]."""
    from sklearn.linear_model import LogisticRegression

    if not confounders or df[t].nunique() < 2:
        return {"share_in_support": None, "min": None, "max": None}
    ps = LogisticRegression(max_iter=2000).fit(df[confounders].to_numpy(float), df[t].to_numpy(int))         .predict_proba(df[confounders].to_numpy(float))[:, 1]
    return {"share_in_support": float(((ps >= 0.05) & (ps <= 0.95)).mean()), "min": float(ps.min()),
            "max": float(ps.max())}


def run(df: pd.DataFrame, t: str, y: str, confounders: list[str], which: tuple[str, ...] = ESTIMATORS,
        refute: bool = True, seed: int = 0) -> list[Estimate]:
    out = []
    for name in which:
        try:
            if name == "naive":
                out.append(naive(df, t, y))
            elif name == "backdoor":
                out.append(backdoor(df, t, y, confounders, refute=refute, seed=seed))
            elif name == "dml":
                out.append(dml(df, t, y, confounders, seed=seed))
        except Exception as e:
            log.warning("estimator %s failed: %s", name, e)
            out.append(Estimate(name, float("nan"), None, None, len(df), int(df[t].sum()), "failed",
                                note=f"{type(e).__name__}: {e}"[:300]))
    return out
