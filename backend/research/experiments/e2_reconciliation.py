"""E2 Process-finance reconciliation.

Controlled variation: known inconsistencies injected into the synthetic ABC Retail P2P/O2C data (purchase orders,
goods receipts, supplier and customer invoices, payments, stock counts and cash balances), loaded through the real
ingestion pipeline into a throwaway database. Question: do the C1 ledger and graph validators detect them, and do
the C2 evidence gates stop a recommendation from being made on inconsistent or out-of-date books?

The ablation "no financial reconciliation" has no validator, so its detection rate is zero by construction; the
measurable consequence reported here is what a planner without C1 would take as input (the disputed stock count).
"""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal

import numpy as np
from sqlalchemy import select

from app.models import Organization, ReconciliationException
from app.services.c1 import run as c1run
from app.services.c2 import engine as c2
from app.services.c2.context import build_context
from app.services.ingestion import service
from app.services.synthetic import abc_retail
from research.common import Experiment, ci, rate
from research.system import temp_system

DEFECTS = {
    "price_variance": "Supplier invoice billed 8 % above the received value",
    "price_variance_small": "Supplier invoice billed 0.3 % above (below the 0.5 % tolerance: a miss is expected)",
    "invoice_without_po": "Supplier invoice references a purchase order that does not exist",
    "over_receipt": "Goods receipt quantity above the quantity ordered",
    "receipt_without_po": "Goods receipt references a purchase order that does not exist",
    "over_shipment": "Shipment quantity above the quantity ordered",
    "billing_variance": "Customer invoice billed 10 % above the shipped value",
    "overpayment": "Customer payment 50 % above the invoice amount",
    "unapplied_payment": "Payment references an invoice that does not exist",
    "inventory_mismatch": "Closing stock count 25 units above the roll-forward",
    "cash_mismatch": "Closing cash balance 75,000 above the roll-forward",
}


def _read(files):
    out = {}
    for kind, name, content in files:
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8"))))
        out[kind] = (name, rows)
    return out


def _write(tables) -> list[tuple[str, str, bytes]]:
    files = []
    for kind, (name, rows) in tables.items():
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        files.append((kind, name, buf.getvalue().encode("utf-8")))
    return files


def inject(tables: dict, seed: int, manifest: dict) -> list[dict]:
    """Inject one defect of each type on distinct objects; return the expected (code, object_key) per defect."""
    rng = np.random.default_rng([seed, 2002])
    pick = lambda xs: xs[int(rng.integers(len(xs)))]  # noqa: E731
    T = {k: rows for k, (_, rows) in tables.items()}
    used_po, used_so, used_sku = set(), set(), set()
    planted_inv = {i["key"] for i in manifest["injected_issues"] if i["type"] == "price_variance"}
    out = []

    pos = {r["po_number"] for r in T["purchase_orders"]}
    received_pos = {r["po_number"] for r in T["goods_receipts"] if r["po_number"] in pos}
    ap = [r for r in T["invoices"] if r["invoice_type"] == "AP" and r["reference_number"] in received_pos
          and r["invoice_number"] not in planted_inv]
    inv = pick(ap)
    inv["amount"] = str((Decimal(inv["amount"]) * Decimal("1.08")).quantize(Decimal("0.01")))
    used_po.add(inv["reference_number"])
    out.append({"defect": "price_variance", "code": "price_variance", "key": inv["reference_number"]})

    inv = pick([r for r in ap if r["reference_number"] not in used_po])
    inv["amount"] = str((Decimal(inv["amount"]) * Decimal("1.003")).quantize(Decimal("0.01")))
    used_po.add(inv["reference_number"])
    out.append({"defect": "price_variance_small", "code": "price_variance", "key": inv["reference_number"]})

    inv = pick([r for r in T["invoices"] if r["invoice_type"] == "AP" and r["reference_number"] not in used_po])
    used_po.add(inv["reference_number"])
    inv["reference_number"] = "PO-88888"
    out.append({"defect": "invoice_without_po", "code": "invoice_without_po", "key": inv["invoice_number"]})

    ordered = {(r["po_number"], r["sku"]): Decimal(r["ordered_qty"]) for r in T["purchase_orders"]}
    grn = pick([r for r in T["goods_receipts"] if r["po_number"] in pos and r["po_number"] not in used_po])
    grn["received_qty"] = str(int(Decimal(grn["received_qty"]) + ordered[(grn["po_number"], grn["sku"])]))
    used_po.add(grn["po_number"])
    used_sku.add(grn["sku"])
    out.append({"defect": "over_receipt", "code": "over_receipt", "key": f"{grn['po_number']}/{grn['sku']}"})

    grn = pick([r for r in T["goods_receipts"] if r["po_number"] in pos and r["po_number"] not in used_po])
    grn["po_number"] = "PO-77777"
    used_sku.add(grn["sku"])
    out.append({"defect": "receipt_without_po", "code": "receipt_without_po",
                "key": f"{grn['receipt_number']}/{grn['sku']}"})

    so_qty = {(r["so_number"], r["sku"]): Decimal(r["quantity"]) for r in T["sales_orders"]}
    shp = pick(T["fulfilments"])
    shp["fulfilled_qty"] = str(int(Decimal(shp["fulfilled_qty"]) + so_qty[(shp["so_number"], shp["sku"])]))
    used_so.add(shp["so_number"])
    used_sku.add(shp["sku"])
    out.append({"defect": "over_shipment", "code": "over_shipment", "key": f"{shp['so_number']}/{shp['sku']}"})

    shipped = {r["so_number"] for r in T["fulfilments"]}
    ar = [r for r in T["invoices"] if r["invoice_type"] == "AR" and r["reference_number"] in shipped
          and r["reference_number"] not in used_so]
    inv = pick(ar)
    inv["amount"] = str((Decimal(inv["amount"]) * Decimal("1.10")).quantize(Decimal("0.01")))
    used_so.add(inv["reference_number"])
    out.append({"defect": "billing_variance", "code": "billing_variance", "key": inv["reference_number"]})

    inv_amount = {r["invoice_number"]: Decimal(r["amount"]) for r in T["invoices"]}
    ar_numbers = {r["invoice_number"] for r in T["invoices"] if r["invoice_type"] == "AR"
                  and r["reference_number"] not in used_so}
    pay = pick([r for r in T["payments"] if r["direction"] == "IN" and r["invoice_number"] in ar_numbers])
    pay["amount"] = str((inv_amount[pay["invoice_number"]] * Decimal("1.5")).quantize(Decimal("0.01")))
    out.append({"defect": "overpayment", "code": "overpayment", "key": pay["invoice_number"]})

    pay = pick([r for r in T["payments"] if r["invoice_number"] != out[-1]["key"]])
    pay["invoice_number"] = "INV-66666"
    out.append({"defect": "unapplied_payment", "code": "unapplied_payment", "key": pay["payment_number"]})

    closing = max(r["as_of"] for r in T["inventory_snapshot"])
    snap = pick([r for r in T["inventory_snapshot"] if r["as_of"] == closing and r["sku"] not in used_sku])
    snap["on_hand_qty"] = str(int(Decimal(snap["on_hand_qty"])) + 25)
    out.append({"defect": "inventory_mismatch", "code": "inventory_mismatch", "key": f"{snap['sku']}@{snap['warehouse']}",
                "sku": snap["sku"]})

    cash = max(T["cash_balance"], key=lambda r: r["as_of"])
    cash["amount"] = str(Decimal(cash["amount"]) + Decimal("75000"))
    out.append({"defect": "cash_mismatch", "code": "cash_mismatch", "key": cash["as_of"]})
    return out


def _load(sys, files, user, h, org_id, label):
    with sys.factory() as db:
        org = db.get(Organization, uuid.UUID(str(org_id)))
        uid = None
        for kind, name, content in files:
            v = service.upload(db, org, uid, kind=kind, filename=name, content=content,
                               dataset_name=f"{label} - {kind}", description="SYNTHETIC experiment data",
                               is_synthetic=True)
            service.commit_version(db, org, v, uid)
            db.commit()
        c1run.execute(db, org, None)
        db.commit()
        exc = db.scalars(select(ReconciliationException).where(
            ReconciliationException.organization_id == org.id)).all()
        return [{"code": e.code, "key": e.object_key, "severity": e.severity, "check": e.check} for e in exc]


def _readiness(sys, org_id, sku) -> dict:
    with sys.factory() as db:
        org = db.get(Organization, uuid.UUID(str(org_id)))
        ctx = build_context(db, org, "inventory_replenishment", sku, None)
        res = c2.evaluate(ctx, samples=500)
        oh = next(i for i in res["items"] if i["key"] == "on_hand")
        rec = next(i for i in res["items"] if i["key"] == "reconciliation")
        return {"readiness": res["readiness_status"], "action": res["recommended_action"], "on_hand": oh["basis"],
                "on_hand_status": oh["status"], "reconciliation_gate": rec["status"],
                "stock_used": ctx.on_hand.value if ctx.on_hand else None,
                "stock_alternative": ctx.on_hand_alternative.value if ctx.on_hand_alternative else None}


def run(scale: str = "full", out_dir=None) -> dict:
    seeds = [42, 43, 44] if scale == "full" else [42]
    ex = Experiment("E2", "Process-finance reconciliation",
                    "Do the ledger and graph validators detect inconsistent P2P/O2C/ledger values and stop invalid "
                    "recommendations?", {"generator_seeds": seeds, "defects": DEFECTS,
                                         "database": "temporary SQLite, real ingestion + reconciliation pipeline"})
    runs = []
    with temp_system() as sys:
        user = sys.user()
        for seed in seeds:
            files, manifest = abc_retail.generate(seed)
            clean_org, hc = sys.org(user, f"E2 clean {seed} (synthetic)")
            clean = _load(sys, files, user, hc, clean_org, f"clean-{seed}")
            tables = _read(files)
            expected = inject(tables, seed, manifest)
            bad_org, hb = sys.org(user, f"E2 injected {seed} (synthetic)")
            dirty = _load(sys, _write(tables), user, hb, bad_org, f"injected-{seed}")
            sku = next(e["sku"] for e in expected if e["defect"] == "inventory_mismatch")
            r_clean, r_dirty = _readiness(sys, clean_org, sku), _readiness(sys, bad_org, sku)
            # commit one more (changed) file without reconciling: the reconciled state is now out of date
            with sys.factory() as db:
                org = db.get(Organization, uuid.UUID(str(bad_org)))
                name, rows = tables["cash_balance"]
                rows = [dict(r) for r in rows]
                rows[0]["min_cash_reserve"] = str(Decimal(rows[0]["min_cash_reserve"]) + 1)
                v = service.upload(db, org, None, kind="cash_balance", filename="late.csv",
                                   content=_write({"cash_balance": (name, rows)})[0][2],
                                   dataset_name="late change", is_synthetic=True)
                service.commit_version(db, org, v, None)
                db.commit()
            r_stale = _readiness(sys, bad_org, sku)
            clean_err = {(f["code"], f["key"]) for f in clean if f["severity"] == "error"}
            dirty_err = {(f["code"], f["key"]) for f in dirty if f["severity"] == "error"}
            for e in expected:
                e["detected"] = (e["code"], e["key"]) in dirty_err
            exp_keys = {(e["code"], e["key"]) for e in expected}
            runs.append({"seed": seed, "expected": expected, "clean_errors": sorted(clean_err),
                         "planted_in_generator": manifest["injected_issues"],
                         "new_errors_not_injected": sorted(dirty_err - clean_err - exp_keys),
                         "readiness": {"clean": r_clean, "injected": r_dirty, "after_late_change": r_stale},
                         "sku": sku})
    ex.raw["runs"] = runs

    rows = []
    for d, desc in DEFECTS.items():
        hits = [e["detected"] for r in runs for e in r["expected"] if e["defect"] == d]
        rows.append([d, desc, ci(rate(hits), 0, pct=True)])
    allhits = [e["detected"] for r in runs for e in r["expected"] if e["defect"] != "price_variance_small"]
    rows.append(["all above tolerance", "All injected defects except the below-tolerance variance",
                 ci(rate(allhits), 0, pct=True)])
    ex.table(f"Detection of injected defects ({len(seeds)} generated companies, one of each defect per company)",
             ["Defect", "Injected inconsistency", "Detected (exact code and object)"], rows)

    rows = [[r["seed"], len(r["clean_errors"]), ", ".join(f"{c} {k}" for c, k in r["clean_errors"]) or "—",
             len(r["new_errors_not_injected"])] for r in runs]
    ex.table("Error-level findings on clean data and secondary findings after injection",
             ["Seed", "Errors on clean data", "Which (the generator plants some by design)",
              "Extra errors after injection (not one of the injected keys)"], rows,
             "The generator plants an unmatched goods receipt and an over-billed supplier invoice in every company. "
             "Extra errors are consequences of an injected defect elsewhere in the books (for example an "
             "over-receipt also breaks the stock roll-forward).")

    rows = []
    for r in runs:
        for k in ("clean", "injected", "after_late_change"):
            x = r["readiness"][k]
            rows.append([r["seed"], r["sku"], k.replace("_", " "), x["reconciliation_gate"],
                         f"{x['on_hand_status']} ({x['on_hand']})", x["readiness"], x["action"],
                         f"{x['stock_used']:g}" + (f" / {x['stock_alternative']:g}" if x["stock_alternative"]
                                                   is not None else "")])
    ex.table("C2 replenishment evidence for the product whose stock count was altered",
             ["Seed", "SKU", "Data", "Reconciliation gate", "Stock gate", "Readiness", "Action",
              "Stock: count / roll-forward"], rows,
             "Without C1 a planner would take the altered count as the stock position; with C1 the count is shown "
             "as disputed next to the roll-forward value, and a change after reconciliation blocks the decision.")

    det = rate(allhits)
    blocked = sum(r["readiness"]["after_late_change"]["readiness"] == "INSUFFICIENT" for r in runs)
    disputed = sum(r["readiness"]["injected"]["on_hand"] == "disputed" for r in runs)
    ex.findings += [
        f"C1 detected {det['k']}/{det['n']} injected defects above tolerance with the exact code and object; the "
        f"0.3 % invoice variance was detected in {sum(e['detected'] for r in runs for e in r['expected'] if e['defect'] == 'price_variance_small')}/{len(runs)} companies "
        "(it is inside the 0.5 % matching tolerance by design).",
        f"The altered stock count was flagged as disputed by C2 in {disputed}/{len(runs)} companies.",
        f"Committing data after reconciliation made the evidence INSUFFICIENT in {blocked}/{len(runs)} companies "
        "(the reconciliation gate fails until reconciliation is re-run).",
        "Without C1 (ablation) none of these checks exist: detection is zero by construction and the planner reads "
        "the altered count as true.",
    ]
    ex.limitations += [
        "Each defect is injected once per company, at a single magnitude, on synthetic data with a clean structure; "
        "real data has noisier baselines and more ambiguous cases.",
        "Detection is scored on exact code and object; near-misses (a related code on a related object) count as "
        "misses.",
        "The injected defect classes are the ones the C1 rules were written for, so high detection is expected; "
        "the experiment shows the rules work end to end through ingestion, not that they find unknown defect types.",
    ]
    return ex.finish(out_dir)
