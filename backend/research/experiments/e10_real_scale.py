"""E10 Real data at size: Olist order-to-cash, three months (about 240,000 rows).

Question: does the whole C1 pipeline (upload, validation, commit, ledger, reconciliation, process mining) work on a
full real dataset, how long does it take and how much memory does it use, and does it find what is known to be
there?

The Olist data has one property that can be checked exactly: orders that were paid and invoiced but never handed to
a carrier. The converted data holds an AR invoice for each such order and no shipment, so C1 should report every one
of them as a billing variance (billed, not shipped), and nothing else as one. The expected set is computed directly
from the converted files, independently of NexusIQ.

It uses a three-month window (2018-01-01 to 2018-04-01) converted by the Olist adapter
(``--start 2018-01-01 --end 2018-04-01 --out data/converted/olist_3m``), not the full 1.1 million rows: the full set
takes well over half an hour on a laptop. Runs on a temporary SQLite database; PostgreSQL may differ in speed.
"""

from __future__ import annotations

import time
import uuid
from collections import Counter

from sqlalchemy import select

from app.models import Organization
from app.models.finance import ReconciliationException
from app.services.adapters.load import load_dir
from app.services.c1 import run as c1run
from research import real
from research.common import Experiment, ci, fmt, peak_memory_mb, rate
from research.system import temp_system


def _expected(f) -> set[str]:
    inv = real.read(f, "invoices")
    shp = real.read(f, "fulfilments")
    billed = set(inv.loc[inv["invoice_type"] == "AR", "reference_number"])
    return billed - set(shp["so_number"])


def run(scale: str = "full", out_dir=None) -> dict:
    ex = Experiment("E10", "Real data at size: Olist order-to-cash, three months",
                    "Does the whole C1 pipeline run on a full real dataset, at what cost, and does it find the "
                    "orders known to be billed but never shipped?",
                    {"dataset": "olist", "window": ["2018-01-01", "2018-04-01"], "folder": "data/converted/olist_3m"})
    ex.label = real.LABEL_REAL
    f = real.folder("olist_3m")
    if f is None or scale != "full":
        ex.status = ("skipped: data/converted/olist_3m not found" if f is None else
                     "skipped: runs at full scale only")
        ex.findings.append("Not run in this invocation: " + ex.status.split(": ", 1)[1] + ".")
        return ex.finish(out_dir)
    expected = _expected(f)
    m = real.manifest(f)
    rows_total = sum(x.get("rows", 0) or 0 for x in m["upload_order"])
    with temp_system() as S:
        u = S.user()
        oid, _ = S.org(u, "Olist 3 months (real)")
        with S.factory() as db:
            org = db.get(Organization, uuid.UUID(oid))
            org.base_currency, org.timezone = m["organization_currency"], m["organization_timezone"]
            db.commit()
            t0 = time.perf_counter()
            loaded = load_dir(db, org, None, f)
            t_load = time.perf_counter() - t0
            mem_load = peak_memory_mb()
            t1 = time.perf_counter()
            summary = c1run.execute(db, org, None)
            t_recon = time.perf_counter() - t1
            mem_recon = peak_memory_mb()
            exc = db.scalars(select(ReconciliationException).where(
                ReconciliationException.organization_id == org.id)).all()
            found = {x.object_key for x in exc if x.code == "billing_variance"}
            codes = Counter((x.check, x.code, x.severity) for x in exc)
    tp, fp, fn = len(found & expected), len(found - expected), len(expected - found)
    rejected = sum(x.get("rejected", 0) or 0 for x in loaded)
    ex.table("Scale and cost (temporary SQLite database, this machine)", ["Measure", "Value"], [
        ["Rows uploaded", fmt(rows_total, 0)], ["Files", len(loaded)], ["Rows rejected", rejected],
        ["Upload, validate and commit (min)", fmt(t_load / 60, 1)],
        ["Ledger, reconciliation and process mining (min)", fmt(t_recon / 60, 1)],
        ["Journal entries", fmt(summary.get("journal_entries"), 0)],
        ["Ledger balanced", "yes" if summary.get("balanced") else "NO"],
        ["Peak process memory after load (MB)", fmt(mem_load, 0)],
        ["Peak process memory after reconciliation (MB)", fmt(mem_recon, 0)],
    ])
    ex.table("Known defect: orders billed but never handed to a carrier", ["Measure", "Value"], [
        ["Expected from the converted files", len(expected)], ["Reported by C1 as billing_variance", len(found)],
        ["Found and expected", tp], ["Reported but not expected", fp], ["Expected but missed", fn],
        ["Recall", ci(rate([True] * tp + [False] * fn), 1, pct=True)],
        ["Precision", ci(rate([True] * tp + [False] * fp), 1, pct=True)],
    ])
    ex.table("All reconciliation exceptions in the window", ["Check", "Code", "Severity", "Count"],
             [[a, b, c, n] for (a, b, c), n in codes.most_common()])
    ex.raw.update({"seconds_load": t_load, "seconds_reconcile": t_recon, "memory_mb": [mem_load, mem_recon],
                   "codes": {f"{a}/{b}/{c}": n for (a, b, c), n in codes.items()}, "missed": sorted(expected - found)[:50],
                   "unexpected": sorted(found - expected)[:50]})
    ex.findings += [
        f"Three months of Olist ({fmt(rows_total, 0)} rows) loaded with {rejected} rejected rows in "
        f"{t_load / 60:.1f} min, and reconciliation with process mining took {t_recon / 60:.1f} min on a temporary "
        f"SQLite database; peak process memory was {fmt(mem_recon, 0)} MB.",
        f"C1 reported {len(found)} orders as billed but not shipped; {tp} of the {len(expected)} known cases were "
        f"found, {fn} missed and {fp} reported without being expected.",
    ]
    if mem_recon and mem_recon > 512:
        ex.findings.append(f"Peak memory ({fmt(mem_recon, 0)} MB) is above the 512 MB of Render's free instance: a "
                           "dataset of this size needs a larger instance or a smaller upload window.")
    ex.limitations.append("A three-month window, not the full 1.1 million rows; time and memory for the full set "
                          "were not measured.")
    ex.limitations += [
        "Timings are from one run on a Windows laptop with SQLite; PostgreSQL and other hardware will differ.",
        "Peak memory is that of the whole experiment process, including the test web app and libraries.",
    ]
    return ex.finish(out_dir)
