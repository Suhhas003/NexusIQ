"""M8: every experiment runs end to end at a tiny size and produces well-formed, labelled results."""

import json

import pytest

from research.run_all import EXPERIMENTS, render


@pytest.mark.parametrize("key", list(EXPERIMENTS))
def test_experiment_smoke(key, tmp_path):
    res = EXPERIMENTS[key].run("smoke", tmp_path)
    assert res["key"] == key and res["label"] == "SIMULATED_ON_SYNTHETIC_DATA"
    assert res["tables"] and all(t["rows"] for t in res["tables"])
    assert res["findings"] and res["limitations"]
    saved = json.loads((tmp_path / f"{key}.json").read_text(encoding="utf-8"))
    assert saved["tables"] == json.loads(json.dumps(res["tables"], default=str))
    md = render([saved], "smoke")
    assert "SIMULATED on SYNTHETIC data" in md and f"## {key}" in md
