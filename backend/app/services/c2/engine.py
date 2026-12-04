"""Turn gates and value of information into one of four recommended actions.

* READY                                   -> PROCEED (with the expected-best order and its alternatives)
* INSUFFICIENT, a failed hard gate cannot be acquired (e.g. too little history)
                                          -> ABSTAIN
* INSUFFICIENT, every failed gate can be acquired but not before the decision deadline
                                          -> ABSTAIN
* INSUFFICIENT, every failed gate can be acquired in time
                                          -> REQUEST_INFORMATION (the failed items, ranked by net VOI where the
                                             model can score them)
* CONDITIONAL, some uncertain item has net VOI above the threshold
                                          -> REQUEST_INFORMATION (those items, ranked)
* CONDITIONAL, no item is worth acquiring -> CONSERVATIVE_ALTERNATIVES (robust order, with caveats)

For decision types without a VOI model, CONDITIONAL maps to CONSERVATIVE_ALTERNATIVES.
"""

import hashlib
import json

from app.services.c2 import gates, voi
from app.services.c2.context import EvidenceContext
from app.services.c2.requirements import DECISION_TYPES

ENGINE_VERSION = "c2-evidence-1"
VOI_THRESHOLD = 500.0  # rupees of net value of information that justify asking (assumption, overridable)
DEADLINE_DAYS = 7  # days available to collect information before deciding (assumption, overridable)


def evaluate(ctx: EvidenceContext, *, threshold: float = VOI_THRESHOLD, deadline_days: int = DEADLINE_DAYS,
             horizon: int = voi.HORIZON_DAYS, samples: int = voi.SAMPLES, seed: int = voi.SEED) -> dict:
    readiness, items, metrics = gates.evaluate(ctx)
    by_key = {i["key"]: i for i in items}
    model = None
    if DECISION_TYPES[ctx.decision_type]["voi"]:
        model = voi.run(ctx, by_key, horizon=horizon, samples=samples, seed=seed)

    failed = [i for i in items if i["hard"] and i["status"] == "FAIL"]
    net = {r["key"]: r for r in (model or {}).get("voi", [])} if model and model.get("model_ran") else {}
    reasons: list[str] = []
    requests: list[dict] = []

    if readiness == "READY":
        action = "PROCEED"
        reasons.append("Every required item passes its gate.")
    elif readiness == "INSUFFICIENT":
        blocked = [i for i in failed if not i["acquirable"]]
        slow = [i for i in failed if i["acquirable"] and i["acquisition"]["days"] > deadline_days]
        if blocked:
            action = "ABSTAIN"
            reasons += [f"{i['label']}: {i['message']}" for i in blocked]
            reasons.append("This cannot be fixed by asking for information, so NexusIQ will not recommend an order.")
        elif slow:
            action = "ABSTAIN"
            reasons += [f"{i['label']} takes {i['acquisition']['days']} days to obtain; the decision is due in "
                        f"{deadline_days}." for i in slow]
        else:
            action = "REQUEST_INFORMATION"
            reasons.append("Required evidence is missing; it can be obtained before the decision is due.")
            for i in failed:
                r = net.get(i["key"])
                requests.append(_request(i, r))
            requests.sort(key=lambda r: (r["net_voi"] is None, -(r["net_voi"] or 0)))
    else:  # CONDITIONAL
        worth = [r for r in net.values() if r["net_voi"] > threshold]
        if worth:
            action = "REQUEST_INFORMATION"
            reasons.append(f"Confirming {', '.join(r['label'].lower() for r in worth)} is expected to be worth more "
                           f"than it costs (net VOI above {threshold:,.0f}).")
            requests = [_request(by_key[r["key"]], r) for r in sorted(worth, key=lambda r: -r["net_voi"])]
        else:
            action = "CONSERVATIVE_ALTERNATIVES"
            caveats = [i for i in items if i["status"] != "PASS"]
            reasons.append("The decision can go ahead with caveats: "
                           + "; ".join(f"{i['label'].lower()} ({i['status'].lower()})" for i in caveats) + ".")
            if net:
                reasons.append(f"No missing item is worth acquiring (largest net VOI "
                               f"{max(r['net_voi'] for r in net.values()):,.0f}, threshold {threshold:,.0f}), so "
                               "the robust order is shown next to the expected-best one.")

    content = {
        "decision_type": ctx.decision_type, "scope": {"sku": ctx.sku}, "as_of": ctx.as_of.isoformat(),
        "is_synthetic": ctx.is_synthetic, "data_fingerprint": ctx.data_fingerprint,
        "reconciliation_run_id": ctx.reconciliation_run_id,
        "readiness_status": readiness, "recommended_action": action, "reasons": reasons,
        "requests": requests, "items": items, "metrics": metrics, "model": model,
        "parameters": {"voi_threshold": threshold, "deadline_days": deadline_days, "horizon_days": horizon,
                       "samples": samples, "seed": seed},
        "engine_version": ENGINE_VERSION,
        "label": "SYNTHETIC" if ctx.is_synthetic else "OBSERVED_DATA",
        "estimate_kind": "PREDICTIVE_SIMULATION" if model and model.get("model_ran") else None,
    }
    return content


def _request(item: dict, voi_row: dict | None) -> dict:
    return {"key": item["key"], "label": item["label"], "action": item["acquisition"]["action"],
            "cost": item["acquisition"]["cost"], "days": item["acquisition"]["days"],
            "voi": voi_row["voi"] if voi_row else None, "net_voi": voi_row["net_voi"] if voi_row else None,
            "required": item["hard"] and item["status"] == "FAIL"}


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()
