"""C3 ground-truth recovery on the synthetic SCM: adjusted estimators recover the true ATE of the promotion on the
target, substitute and complement; the naive comparison is biased by the designed confounding."""

import math

import pytest

from app.services.causal import estimators as est
from app.services.causal import scm


@pytest.fixture(scope="module")
def panel():
    return scm.simulate(stores=40, weeks=52, seed=7)


@pytest.fixture(scope="module")
def results(panel):
    return {role: {e.estimator: e for e in est.run(panel.data, "promo", role, scm.CONFOUNDERS, refute=False)}
            for role in ("target", "substitute", "complement")}


def test_truth_matches_design(panel):
    # Effects are multiplicative on expected units, so the realised percentage ATE matches the design closely.
    for role, design in scm.DEFAULT_EFFECTS.items():
        assert panel.truth[role]["ate_pct"] == pytest.approx(design * 100, abs=2.0)
    assert 0.15 < panel.params["promoted_share"] < 0.45


@pytest.mark.parametrize("role", ["target", "substitute", "complement"])
def test_adjusted_estimators_recover_truth(panel, results, role):
    truth = panel.truth[role]["ate_units"]
    # DML (flexible nuisance models, effect averaged over units) is within 10 %. The backdoor estimator is a linear,
    # constant-effect regression while the true effects are multiplicative, so it is allowed 25 % (it is ~17 % off on
    # the complement at this seed): a real limitation reported in docs/CAUSAL.md.
    for name, tol in (("backdoor", 0.25), ("dml", 0.10)):
        e = results[role][name]
        assert math.copysign(1, e.ate) == math.copysign(1, truth), (role, name)
        assert abs(e.ate - truth) / abs(truth) < tol, (role, name, e.ate, truth)
    dml = results[role]["dml"]
    assert dml.ci_low < dml.ate < dml.ci_high
    assert dml.ci_low - 0.1 * abs(truth) <= truth <= dml.ci_high + 0.1 * abs(truth)


def test_naive_is_biased_by_confounding(panel, results):
    # Promotions go to busy stores in peak season: naive overstates own and complement effects and hides most of the
    # cannibalisation of the substitute.
    for role in ("target", "complement"):
        assert results[role]["naive"].ate > panel.truth[role]["ate_units"] * 1.4
    assert abs(results["substitute"]["naive"].ate) < 0.5 * abs(panel.truth["substitute"]["ate_units"])
    for role in ("target", "substitute", "complement"):
        t = panel.truth[role]["ate_units"]
        assert abs(results[role]["naive"].ate - t) > 3 * abs(results[role]["dml"].ate - t)


def test_without_confounding_naive_is_fine():
    p = scm.simulate(stores=40, weeks=52, seed=3, confounding=0.0)
    # With random assignment the naive difference is unbiased (truth inside its interval), only noisier.
    e = est.naive(p.data, "promo", "target")
    assert e.ci_low <= p.truth["target"]["ate_units"] <= e.ci_high


def test_refutations_pass_on_true_model():
    p = scm.simulate(stores=20, weeks=30, seed=5)
    e = est.backdoor(p.data, "promo", "target", scm.CONFOUNDERS, refute=True, refute_sims=8)
    tests = {r["test"]: r for r in e.refutations}
    assert set(tests) == {"placebo_treatment", "random_common_cause", "data_subset"}
    assert tests["placebo_treatment"]["passed"] is True
    assert abs(tests["placebo_treatment"]["new_effect"]) < 0.2 * e.ate
    assert tests["random_common_cause"]["passed"] is True


def test_overlap_and_small_sample_dml():
    p = scm.simulate(stores=5, weeks=40, seed=9)  # 200 units: linear DML path
    e = est.dml(p.data, "promo", "target", scm.CONFOUNDERS)
    assert "constant effect" in e.method
    assert abs(e.ate - p.truth["target"]["ate_units"]) / p.truth["target"]["ate_units"] < 0.35
    ov = est.overlap(p.data, "promo", scm.CONFOUNDERS)
    assert ov["share_in_support"] > 0.8 and 0 < ov["min"] < ov["max"] < 1
