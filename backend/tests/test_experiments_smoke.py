"""M8: every experiment runs end to end at a tiny size and produces well-formed, labelled results.

Real-data experiments (E7-E10) need the git-ignored public datasets; without them (as in CI) they must report
themselves as skipped with a reason, never fail or invent numbers."""

import json

import pytest

from research.run_all import EXPERIMENTS, SYNTHETIC, render


@pytest.mark.parametrize("key", list(EXPERIMENTS))
def test_experiment_smoke(key, tmp_path):
    res = EXPERIMENTS[key].run("smoke", tmp_path)
    assert res["key"] == key
    if key in SYNTHETIC:
        assert res["label"] == "SIMULATED_ON_SYNTHETIC_DATA" and res["status"] == "ran"
    else:
        assert res["label"].startswith("REAL_")
    if res["status"] == "ran":
        assert res["tables"] and all(t["rows"] for t in res["tables"])
        assert res["findings"] and res["limitations"]
    else:
        assert res["status"].startswith("skipped: ") and res["findings"] and not res["tables"]
    saved = json.loads((tmp_path / f"{key}.json").read_text(encoding="utf-8"))
    assert saved["tables"] == json.loads(json.dumps(res["tables"], default=str))
    md = render([saved], "smoke")
    assert "SIMULATED on SYNTHETIC data" in md and f"## {key}" in md
