"""E8 Purchase-to-pay conformance on a real ERP event log (BPI Challenge 2019).

Question: on a real SAP purchasing log, what does NexusIQ's process reconstruction find, and how do its conformance
flags compare with the company's own matching policy?

Each purchase-order item in BPI 2019 carries an item category that states its matching policy:

* ``3-way match, invoice after GR``: the invoice may be recorded only after the goods receipt. An invoice receipt
  before the first goods receipt is a real compliance violation.
* ``3-way match, invoice before GR``: recording the invoice first is allowed, but the invoice should be cleared (paid)
  only after the goods arrive. Clearing before the first goods receipt is a violation.
* ``2-way match`` (no goods receipt) and ``Consignment`` (no invoice per item).

That gives a real reference for two questions: does NexusIQ find every real violation (recall), and how many of its
flags are real violations under the item's own policy (precision)?

The adapter maps each item category to the event log's ``matching_policy`` field, and C1 checks each case against the
order its policy requires. As an ablation the same log is also checked with the policy removed, i.e. against the
single reference process (three-way, invoice after GR) for every item, which is what C1 did before.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from types import SimpleNamespace

import pandas as pd

from app.models import Organization
from app.services.adapters.load import load_dir
from app.services.c1 import process
from app.services.c1.state import load_state
from research import real
from research.common import Experiment, ci, fmt, peak_memory_mb, rate
from research.system import temp_system

GR, INV, CLEAR = "Record Goods Receipt", "Record Invoice Receipt", "Clear Invoice"


def _truth(events: pd.DataFrame, cases: pd.DataFrame) -> pd.DataFrame:
    first = events.groupby(["case_id", "activity"])["ts"].min().unstack()
    df = cases.set_index("case_id")[["item_category"]].join(first, how="left")
    gr, inv, clr = (df.get(c) for c in (GR, INV, CLEAR))
    cat = df["item_category"]
    df["inv_before_gr"] = inv.notna() & (gr.isna() | (inv < gr))
    df["clear_before_gr"] = clr.notna() & (gr.isna() | (clr < gr))
    df["violation"] = ((cat == "3-way match, invoice after GR") & df["inv_before_gr"]) | \
                      ((cat == "3-way match, invoice before GR") & df["clear_before_gr"])
    return df


def run(scale: str = "full", out_dir=None) -> dict:
    ex = Experiment("E8", "Purchase-to-pay conformance on a real ERP log (BPI Challenge 2019)",
                    "On a real purchasing log, what does process reconstruction find, and how do its conformance "
                    "flags compare with each item's own matching policy?",
                    {"sample": "every 50th purchase-order item (adapter default)", "scale": scale})
    ex.label = real.LABEL_REAL
    f = real.folder("bpi2019")
    if f is None:
        ex.status = "skipped: data/converted/bpi2019 not found"
        ex.findings.append("Not run on this machine: the BPI 2019 conversion is not present.")
        return ex.finish(out_dir)
    events = real.read(f, "event_log")
    cases = pd.read_csv(f / "extras" / "cases.csv", dtype=str, keep_default_na=False)
    if scale != "full":
        keep = set(cases["case_id"].iloc[:300])
        cases = cases[cases["case_id"].isin(keep)]
        events = events[events["case_id"].isin(keep)]
        sub = f.parent / "_e8_smoke"
        sub.mkdir(exist_ok=True)
        events.to_csv(sub / "bpi2019_event_log.csv", index=False)
        (sub / "manifest.json").write_text(
            '{"dataset": "bpi2019", "title": "BPI 2019 (smoke sample)", "upload_order": '
            '[{"file": "bpi2019_event_log.csv", "kind": "event_log"}]}', encoding="utf-8")
        f = sub
    events["ts"] = pd.to_datetime(events["timestamp"], utc=True)

    with temp_system() as S:
        u = S.user()
        oid, _ = S.org(u, "BPI 2019 real P2P")
        t0 = time.perf_counter()
        with S.factory() as db:
            org = db.get(Organization, uuid.UUID(oid))
            loaded = load_dir(db, org, None, f)
            t_load = time.perf_counter() - t0
            t1 = time.perf_counter()
            state = load_state(db, org)
            mined, findings = process.mine(state)
            t_mine = time.perf_counter() - t1
            n_policy = sum(1 for e in state.events if getattr(e, "matching_policy", None))
            # ablation: the same events without their policy, i.e. the single reference process for every item
            plain = [SimpleNamespace(case_id=e.case_id, activity=e.activity, timestamp=e.timestamp,
                                     event_id=e.event_id, process=e.process, matching_policy=None)
                     for e in state.events]
            _, findings_ref = process.mine(SimpleNamespace(events=plain))
    p2p = mined["processes"].get("P2P", {})
    truth = _truth(events, cases)

    def flagged(fs) -> tuple[dict, set]:
        by_rule = defaultdict(set)
        for fd in fs:
            by_rule[(fd.details["earlier"], fd.details["later"])].add(fd.object_key)
        return by_rule, set().union(*by_rule.values()) if by_rule else set()

    rules, flag_any = flagged(findings)
    rules_ref, flag_ref = flagged(findings_ref)
    order_rules = {("Record Goods Receipt", "Receive Supplier Invoice"), ("Record Goods Receipt", "Pay Supplier Invoice")}
    flag_order = set().union(*(rules[r] for r in order_rules if r in rules)) if rules else set()
    flag_order_ref = set().union(*(rules_ref[r] for r in order_rules if r in rules_ref)) if rules_ref else set()
    truth["flag_gr_inv_ref"] = truth.index.isin(rules_ref[("Record Goods Receipt", "Receive Supplier Invoice")])
    truth["flag_gr_inv"] = truth.index.isin(rules[("Record Goods Receipt", "Receive Supplier Invoice")])

    ex.table("Process reconstruction (NexusIQ C1 on the real log)", ["Measure", "Value"], [
        ["Purchase-order items (cases)", fmt(p2p.get("cases"), 0)],
        ["Events", fmt(p2p.get("events"), 0)],
        ["Events carrying a matching policy", fmt(n_policy, 0)],
        ["Distinct activities", len(p2p.get("activities", {}))],
        ["Variants (PM4Py)", fmt(len(p2p.get("variants", [])), 0)],
        ["Cases covered by the 10 most frequent variants",
         fmt(sum(v["cases"] for v in p2p.get("variants", [])[:10]) / max(1, p2p.get("cases", 1)), 1, pct=True)],
        ["Cases ending with payment (Clear Invoice)", fmt(p2p.get("completed_cases"), 0)],
        ["Median case duration (days)", fmt((p2p.get("case_duration_days") or {}).get("median"), 1)],
        ["Load through the ingestion pipeline (s)", fmt(t_load, 1)],
        ["Reconstruction and conformance (s)", fmt(t_mine, 1)],
        ["Peak process memory (MB)", fmt(peak_memory_mb(), 0)],
        ["Rows rejected on load", sum(x.get("rejected", 0) or 0 for x in loaded)],
    ])

    rows = []
    for cat, g in truth.groupby("item_category"):
        rows.append([cat, len(g), ci(rate(g["inv_before_gr"]), 1, pct=True),
                     ci(rate(g["flag_gr_inv_ref"]), 1, pct=True), ci(rate(g["flag_gr_inv"]), 1, pct=True),
                     int(g["violation"].sum())])
    ex.table("Invoice before goods receipt, by the item's matching policy",
             ["Item category", "Items", "Invoice recorded before GR (from the log)",
              "Flagged 'invoice before GR', single reference process", "Flagged 'invoice before GR', policy-aware",
              "Real violations under the item's policy"], rows,
             note="Real violations: invoice before GR for 'invoice after GR' items; clearing before GR for "
                  "'invoice before GR' items.")

    v = truth["violation"]

    def score(flags: set) -> tuple[dict, dict, int, int, int]:
        f = truth.index.isin(flags)
        tp, fp, fn = int((v & f).sum()), int((~v & f).sum()), int((v & ~f).sum())
        return rate([True] * tp + [False] * fp), rate([True] * tp + [False] * fn), tp, fp, fn

    res = {name: score(fl) for name, fl in (("ref_any", flag_ref), ("pol_any", flag_any),
                                             ("ref_order", flag_order_ref), ("pol_order", flag_order))}
    comp = []
    for label, key in (("Single reference process, all rules", "ref_any"), ("Policy-aware, all rules", "pol_any"),
                       ("Single reference process, goods-receipt order rules", "ref_order"),
                       ("Policy-aware, goods-receipt order rules", "pol_order")):
        prec, rec, tp, fp, fn = res[key]
        comp.append([label, tp + fp, tp, fp, fn, ci(rec, 1, pct=True), ci(prec, 1, pct=True)])
    ex.table("NexusIQ flags against the items' own policies (ablation: without the policy)",
             ["Rule set", "Items flagged", "Real violations flagged", "Flags that are not violations", "Missed",
              "Recall", "Precision"], comp,
             note="Goods-receipt order rules: invoice before GR and payment before GR, the two the policies "
                  "define. 'All rules' adds order creation before receipt or invoice, and invoice before payment.")
    other = defaultdict(int)
    for (a, b), c in rules.items():
        if (a, b) not in order_rules:
            other[f"{b} before or without {a}"] += len(c - set(truth.index[v]))
    other = {k: n for k, n in other.items() if n}
    if other:
        ex.table("Policy-aware flags outside the policies' own definition of a violation", ["Rule", "Items"],
                 [[k, n] for k, n in sorted(other.items(), key=lambda x: -x[1])],
                 note="These are departures from the policy's order that the 'real violation' reading above does "
                      "not count, for example an invoice cleared without a recorded invoice receipt.")
    ex.raw.update({"truth_counts": truth["item_category"].value_counts().to_dict(),
                   "flags_by_rule": {f"{a} -> {b}": len(c) for (a, b), c in rules.items()},
                   "flags_by_rule_reference_only": {f"{a} -> {b}": len(c) for (a, b), c in rules_ref.items()},
                   "policies": p2p.get("conformance", {}).get("policies"),
                   "scores": {k: {"tp": t[2], "fp": t[3], "fn": t[4]} for k, t in res.items()}})

    pa, ra = res["pol_any"][0], res["pol_any"][1]
    po, ro = res["pol_order"][0], res["pol_order"][1]
    pr = res["ref_any"][0]
    ex.findings += [
        f"NexusIQ reconstructed {fmt(p2p.get('cases'), 0)} real purchase-order items into "
        f"{fmt(len(p2p.get('variants', [])), 0)} variants, recognising the SAP activity names through aliases.",
        f"Checked against each item's own matching policy, C1 flagged {ra['k']}/{ra['n']} real violations "
        f"(recall {fmt(ra['rate'], 0, pct=True)}) and {fmt(pa['rate'], 1, pct=True)} of its {pa['n']} flagged items "
        f"are real violations, against {fmt(pr['rate'], 1, pct=True)} of {pr['n']} with the single reference "
        "process. The flags that were wrong only because the company allows the invoice before the goods receipt "
        "are gone. This gain is largely by construction: C1's policy rules and the reference above encode the same "
        "reading of the item categories, so the experiment shows that C1 applies a stated policy correctly on a "
        "real log, not that the reading is the right one.",
        f"Counting only the two rules the policies define (invoice before GR, payment before GR), recall is "
        f"{ro['k']}/{ro['n']} and precision {fmt(po['rate'], 1, pct=True)}"
        + ("; the remaining policy-aware flags are other order departures (listed above), which are anomalies "
           "worth review but not the violations this reference counts." if other else "."),
    ]
    ex.limitations += [
        "A deterministic sample (every 50th item) of the 251,734 items, not the full log.",
        "Item categories describe the intended policy; the 'real violation' rules above are our reading of the "
        "BPI 2019 documentation, applied to first occurrences of each activity. The policy rules in C1 encode the "
        "same reading, so this measures how well C1 applies a known policy, not whether the reading is right.",
        "Amounts are not in the converted log, so value-based checks (price and quantity matching) are not tested.",
    ]
    return ex.finish(out_dir)
