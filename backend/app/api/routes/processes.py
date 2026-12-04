"""C1 process reconstruction and the business dependency graph."""

import threading
from collections import OrderedDict
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.api.deps import DbSession, OrgContext, require
from app.core.errors import AppError, not_found
from app.core.rbac import Permission
from app.models import (
    Fulfilment,
    GoodsReceipt,
    Invoice,
    JournalEntry,
    Payment,
    ProcessEvent,
    PurchaseOrder,
    PurchaseOrderLine,
    SalesOrder,
    SalesOrderLine,
)
from app.services.c1 import graph as c1graph
from app.services.c1 import run as c1run
from app.services.c1.state import current_fingerprint, load_state

router = APIRouter(tags=["process"])
Reader = Annotated[OrgContext, Depends(require(Permission.DATA_READ))]

# Small in-process cache: graph per (organization, data fingerprint). Rebuilt automatically when data changes.
_CACHE: "OrderedDict[tuple, object]" = OrderedDict()
_LOCK = threading.Lock()


def _graph(db, ctx: OrgContext):
    key = (ctx.org_id, current_fingerprint(db, ctx.org_id))
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    g = c1graph.build_graph(load_state(db, ctx.organization))
    with _LOCK:
        _CACHE[key] = g
        while len(_CACHE) > 8:
            _CACHE.popitem(last=False)
    return g


@router.get("/processes/overview")
def process_overview(db: DbSession, ctx: Reader):
    r = c1run.latest_run(db, ctx.org_id)
    if r is None:
        raise AppError(404, "no_reconciliation", "No reconciliation run yet. Run reconciliation first.")
    return {"run_id": str(r.id), "computed_at": r.finished_at.isoformat() if r.finished_at else None,
            "stale": r.data_fingerprint != current_fingerprint(db, ctx.org_id), "is_synthetic": r.is_synthetic,
            "process": r.process, "suppliers": r.summary.get("suppliers", []),
            "customers": r.summary.get("customers", []), "purchase_orders": r.summary.get("purchase_orders", []),
            "order_to_cash": r.summary.get("order_to_cash", {})}


def _rows(db, model, org_id, *conds):
    cols = [c for c in model.__table__.columns if c.name not in ("organization_id", "id")]
    return [{c.name: (str(v) if v is not None and not isinstance(v, (str, int, bool)) else v)
             for c in cols for v in [getattr(r, c.key)]}
            for r in db.scalars(select(model).where(model.organization_id == org_id, *conds)).all()]


@router.get("/processes/cases/{case_id}")
def case_detail(case_id: str, db: DbSession, ctx: Reader):
    """Everything known about one P2P (PO) or O2C (SO) case: events, records and the journal entries they posted."""
    org = ctx.org_id
    events = db.scalars(select(ProcessEvent).where(ProcessEvent.organization_id == org,
                                                   ProcessEvent.case_id == case_id)).all()
    po = db.scalars(select(PurchaseOrder).where(PurchaseOrder.organization_id == org,
                                                PurchaseOrder.po_number == case_id)).first()
    so = db.scalars(select(SalesOrder).where(SalesOrder.organization_id == org,
                                             SalesOrder.so_number == case_id)).first()
    if not events and po is None and so is None:
        raise not_found("Case")
    records: dict = {}
    keys: list[tuple[str, str]] = []
    if po is not None:
        records["purchase_order"] = _rows(db, PurchaseOrder, org, PurchaseOrder.po_number == case_id)
        records["lines"] = _rows(db, PurchaseOrderLine, org, PurchaseOrderLine.po_number == case_id)
        records["goods_receipts"] = _rows(db, GoodsReceipt, org, GoodsReceipt.po_number == case_id)
        keys += [("goods_receipt", f"{g['receipt_number']}/{g['sku']}") for g in records["goods_receipts"]]
    if so is not None:
        records["sales_order"] = _rows(db, SalesOrder, org, SalesOrder.so_number == case_id)
        records["lines"] = _rows(db, SalesOrderLine, org, SalesOrderLine.so_number == case_id)
        records["fulfilments"] = _rows(db, Fulfilment, org, Fulfilment.so_number == case_id)
        keys += [("fulfilment", f"{f['shipment_number']}/{f['sku']}") for f in records["fulfilments"]]
    records["invoices"] = _rows(db, Invoice, org, Invoice.reference_number == case_id)
    inv_numbers = [i["invoice_number"] for i in records["invoices"]]
    records["payments"] = _rows(db, Payment, org, Payment.invoice_number.in_(inv_numbers)) if inv_numbers else []
    keys += [("invoice", n) for n in inv_numbers] + [("payment", p["payment_number"]) for p in records["payments"]]

    journal = []
    r = c1run.latest_run(db, org)
    if r is not None and keys:
        for e in db.scalars(select(JournalEntry).where(JournalEntry.run_id == r.id)
                            .where(JournalEntry.source_key.in_([k for _, k in keys]))
                            .order_by(JournalEntry.entry_no)).all():
            journal.append({"entry_no": e.entry_no, "date": e.entry_date.isoformat(), "rule": e.rule,
                            "source_type": e.source_type, "source_key": e.source_key, "description": e.description,
                            "postings": [{"account": p.account, "debit": str(p.debit), "credit": str(p.credit)}
                                         for p in e.postings]})
    ordered = sorted(events, key=lambda e: (e.timestamp, e.event_id))
    return {"case_id": case_id, "process": "P2P" if po is not None else "O2C" if so is not None else
            (ordered[0].process if ordered else None),
            "events": [{"event_id": e.event_id, "activity": e.activity, "timestamp": e.timestamp.isoformat(),
                        "resource": e.resource, "object_type": e.object_type, "object_id": e.object_id}
                       for e in ordered],
            "records": records, "journal_entries": journal}


# ---------------- graph ----------------

@router.get("/graph/summary")
def graph_summary(db: DbSession, ctx: Reader):
    return c1graph.summary(_graph(db, ctx))


@router.get("/graph/nodes")
def graph_nodes(db: DbSession, ctx: Reader, q: Annotated[str, Query(min_length=1, max_length=100)],
                limit: Annotated[int, Query(ge=1, le=50)] = 20):
    """Search nodes by key or label (case-insensitive substring)."""
    g = _graph(db, ctx)
    ql = q.lower()
    hits = sorted((n for n, d in g.nodes(data=True) if ql in d["key"].lower() or ql in str(d.get("label", "")).lower()),
                  key=lambda n: (len(n), n))[:limit]
    return [{"id": n, "type": g.nodes[n]["type"], "key": g.nodes[n]["key"], "label": g.nodes[n].get("label"),
             "missing": g.nodes[n].get("missing", False)} for n in hits]


@router.get("/graph/neighborhood")
def graph_neighborhood(db: DbSession, ctx: Reader, node: str, depth: Annotated[int, Query(ge=1, le=3)] = 1,
                       limit: Annotated[int, Query(ge=10, le=300)] = 150):
    try:
        return c1graph.neighborhood(_graph(db, ctx), node, depth, limit)
    except KeyError:
        raise not_found("Graph node") from None


@router.get("/graph/impact")
def graph_impact(db: DbSession, ctx: Reader, node: str, depth: Annotated[int, Query(ge=1, le=6)] = 4):
    try:
        return c1graph.impact(_graph(db, ctx), node, depth)
    except KeyError:
        raise not_found("Graph node") from None
