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
flags are real violations under the item's own policy (precision)? NexusIQ's rules are one reference process for
every item; they do not read the item category.
"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict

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
    p2p = mined["processes"].get("P2P", {})
    flags = defaultdict(set)
    for fd in findings:
        flags[(fd.details["earlier"], fd.details["later"])].add(fd.object_key)
    truth = _truth(events, cases)
    flagged_gr_inv = flags[("Record Goods Receipt", "Receive Supplier Invoice")]
    flagged_inv_pay = flags[("Receive Supplier Invoice", "Pay Supplier Invoice")]
    flagged_any = set().union(*flags.values()) if flags else set()
    truth["flag_gr_inv"] = truth.index.isin(flagged_gr_inv)
    truth["flag_any"] = truth.index.isin(flagged_any)

    ex.table("Process reconstruction (NexusIQ C1 on the real log)", ["Measure", "Value"], [
        ["Purchase-order items (cases)", fmt(p2p.get("cases"), 0)],
        ["Events", fmt(p2p.get("events"), 0)],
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
        rows.append([cat, len(g), ci(rate(g["inv_before_gr"]), 1, pct=True), ci(rate(g["flag_gr_inv"]), 1, pct=True),
                     int(g["violation"].sum())])
    ex.table("Invoice before goods receipt, by the item's matching policy",
             ["Item category", "Items", "Invoice recorded before GR (from the log)",
              "Flagged by NexusIQ (GR before invoice rule)", "Real violations under the item's policy"], rows,
             note="Real violations: invoice before GR for 'invoice after GR' items; clearing before GR for "
                  "'invoice before GR' items.")

    v = truth["violation"]
    tp = int((v & truth["flag_any"]).sum())
    fp = int((~v & truth["flag_any"]).sum())
    fn = int((v & ~truth["flag_any"]).sum())
    prec = rate([True] * tp + [False] * fp)
    rec = rate([True] * tp + [False] * fn)
    ex.table("NexusIQ flags against the items' own policies", ["Measure", "Value"], [
        ["Items with a real violation", int(v.sum())],
        ["Items NexusIQ flagged (any rule)", int(truth["flag_any"].sum())],
        ["Recall: real violations flagged", ci(rec, 1, pct=True)],
        ["Precision: flags that are real violations", ci(prec, 1, pct=True)],
        ["Flags on 'invoice before GR' items whose invoice came first (allowed by policy)",
         int((truth["flag_gr_inv"] & (truth["item_category"] == "3-way match, invoice before GR")
              & truth["inv_before_gr"]).sum())],
        ["Items flagged for clearing an invoice that was never recorded", len(flagged_inv_pay)],
    ])
    ex.raw.update({"truth_counts": truth["item_category"].value_counts().to_dict(),
                   "flags_by_rule": {f"{a} -> {b}": len(c) for (a, b), c in flags.items()},
                   "tp": tp, "fp": fp, "fn": fn})
    ex.findings += [
        f"NexusIQ reconstructed {fmt(p2p.get('cases'), 0)} real purchase-order items into "
        f"{fmt(len(p2p.get('variants', [])), 0)} variants, recognising the SAP activity names through aliases.",
        f"It flagged {rec['k']}/{rec['n']} items that violate their own matching policy (recall "
        f"{fmt(rec['rate'], 0, pct=True)}), but only {fmt(prec['rate'], 1, pct=True)} of its {tp + fp} flags are "
        "violations under the item's policy: its single reference process treats 'invoice before goods receipt' "
        "as an error even where the company allows it.",
        "A policy-aware rule set (reading the item category) would be needed before using these flags for "
        "compliance on this kind of log.",
    ]
    ex.limitations += [
        "A deterministic sample (every 50th item) of the 251,734 items, not the full log.",
        "Item categories describe the intended policy; the 'real violation' rules above are our reading of the "
        "BPI 2019 documentation, applied to first occurrences of each activity.",
        "Amounts are not in the converted log, so value-based checks (price and quantity matching) are not tested.",
    ]
    return ex.finish(out_dir)
