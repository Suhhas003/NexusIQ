"""Synthetic structural causal model (SCM) for a promotional price cut, with known ground truth.

Units are store-weeks. A promotion (10 % price cut) on target product A is assigned non-randomly: managers promote
more in busy stores, in peak season and after weak weeks. The same factors drive demand, so a naive comparison of
promoted and non-promoted weeks is biased. Every unit has both potential outcomes Y(0) and Y(1) drawn with the same
noise, so the true average treatment effect (ATE) on each product is known exactly.

DAG (all observed):
    traffic -> promo, traffic -> Y_A, Y_B, Y_C
    season  -> promo, season  -> Y_A, Y_B, Y_C
    lag_A   -> promo, lag_A   -> Y_A
    promo   -> Y_A (own effect, +), Y_B (substitute, -), Y_C (complement, +)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

SCM_VERSION = "c3-scm-1"
# Multiplicative effects of the promotion on expected weekly units (the design parameters).
DEFAULT_EFFECTS = {"target": 0.45, "substitute": -0.25, "complement": 0.30}
BASE_UNITS = {"target": 60.0, "substitute": 45.0, "complement": 35.0}
CONFOUNDERS = ["traffic", "season", "lag_target"]
DAG_EDGES = [("traffic", "promo"), ("season", "promo"), ("lag_target", "promo"),
             ("traffic", "target"), ("season", "target"), ("lag_target", "target"),
             ("traffic", "substitute"), ("season", "substitute"),
             ("traffic", "complement"), ("season", "complement"),
             ("promo", "target"), ("promo", "substitute"), ("promo", "complement")]


@dataclass
class SyntheticPanel:
    data: pd.DataFrame  # observed: confounders, promo, observed outcomes
    truth: dict[str, dict[str, float]]  # role -> {ate_units, ate_pct, att_units}
    params: dict


def simulate(stores: int = 40, weeks: int = 52, seed: int = 7, effects: dict[str, float] | None = None,
             confounding: float = 1.0) -> SyntheticPanel:
    """Draw a store-week panel. ``confounding`` scales how strongly traffic/season/lag drive promotion (0 = random)."""
    eff = {**DEFAULT_EFFECTS, **(effects or {})}
    rng = np.random.default_rng(seed)
    n = stores * weeks
    store = np.repeat(np.arange(stores), weeks)
    week = np.tile(np.arange(weeks), stores)
    traffic = np.repeat(rng.normal(0, 1, stores), weeks) + rng.normal(0, 0.3, n)  # store size + weekly noise
    season = np.sin(2 * np.pi * week / 52)
    lag = rng.normal(0, 1, n)  # standardised previous-week demand shock for A
    logit = -1.0 + confounding * (0.9 * traffic + 0.8 * season - 0.7 * lag)
    promo = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)

    def mean(role: str) -> np.ndarray:
        m = BASE_UNITS[role] * np.exp(0.35 * traffic + 0.25 * season)
        if role == "target":
            m = m * np.exp(0.15 * lag)
        return m

    data = {"store": store, "week": week, "traffic": traffic, "season": season, "lag_target": lag, "promo": promo}
    truth = {}
    for role in ("target", "substitute", "complement"):
        mu0 = mean(role)
        noise = rng.normal(0, 1, n)
        y0 = np.maximum(0.0, mu0 + noise * np.sqrt(mu0))  # Poisson-like spread, shared by both potential outcomes
        mu1 = mu0 * (1 + eff[role])
        y1 = np.maximum(0.0, mu1 + noise * np.sqrt(mu1))
        data[role] = np.where(promo == 1, y1, y0)
        data[f"{role}_y0"], data[f"{role}_y1"] = y0, y1
        ate = float(np.mean(y1 - y0))
        truth[role] = {"ate_units": ate, "ate_pct": ate / float(np.mean(y0)) * 100,
                       "att_units": float(np.mean((y1 - y0)[promo == 1])), "design_effect_pct": eff[role] * 100}
    df = pd.DataFrame(data)
    return SyntheticPanel(df, truth, {"stores": stores, "weeks": weeks, "seed": seed, "effects": eff,
                                      "confounding": confounding, "promoted_share": float(promo.mean()),
                                      "scm_version": SCM_VERSION})


def dag_dot(treatment: str, outcome: str, confounders: list[str]) -> str:
    """DOT graph for DoWhy: every confounder causes treatment and outcome."""
    edges = [f"{c} -> {treatment}; {c} -> {outcome};" for c in confounders]
    return "digraph { " + " ".join(edges) + f" {treatment} -> {outcome}; }}"
