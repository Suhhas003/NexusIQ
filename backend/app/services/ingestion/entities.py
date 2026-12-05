"""Mapping from dataset templates to P2P/O2C entity tables, and idempotent upserts on commit.

Upsert semantics: a committed row creates the entity if its business key is new in the organization, otherwise
updates it in place and moves its lineage (source_version_id, source_row) to the newer version. Entities that
an older version created but a newer version omits are kept (no silent deletion of financial records).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CashBalance,
    Customer,
    Fulfilment,
    GoodsReceipt,
    InventorySnapshot,
    Invoice,
    Payment,
    ProcessEvent,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    SalesOrder,
    SalesOrderLine,
    Supplier,
)
from app.services.ingestion.templates import Template


@dataclass(frozen=True)
class Target:
    model: type
    fields: dict[str, str]  # template field -> model column
    key: tuple[str, ...]  # model columns forming the business key
    defaults: tuple[tuple[str, Any], ...] = ()


def _same(*names: str) -> dict[str, str]:
    return {n: n for n in names}


TARGETS: dict[str, list[Target]] = {
    "suppliers": [Target(Supplier, {"supplier_code": "code", **_same("name", "lead_time_days", "payment_terms_days",
                                                                       "capacity_per_week", "currency")}, ("code",))],
    "customers": [Target(Customer, {"customer_code": "code", **_same("name", "segment", "region",
                                                                       "payment_terms_days")}, ("code",))],
    "products": [Target(Product, _same("sku", "name", "category", "unit_cost", "unit_price", "uom", "substitute_sku",
                                       "complement_sku"), ("sku",), (("uom", "unit"),))],
    "purchase_orders": [
        Target(PurchaseOrder, _same("po_number", "supplier_code", "order_date", "promised_date", "currency"),
               ("po_number",)),
        Target(PurchaseOrderLine, _same("po_number", "sku", "ordered_qty", "unit_cost"), ("po_number", "sku")),
    ],
    "goods_receipts": [Target(GoodsReceipt, _same("receipt_number", "po_number", "sku", "received_qty", "received_at",
                                                  "warehouse"), ("receipt_number", "sku"), (("warehouse", "MAIN"),))],
    "sales_orders": [
        Target(SalesOrder, _same("so_number", "customer_code", "order_date", "promised_date", "currency"),
               ("so_number",)),
        Target(SalesOrderLine, _same("so_number", "sku", "quantity", "unit_price", "discount_pct"), ("so_number", "sku"),
               (("discount_pct", Decimal("0")),)),
    ],
    "fulfilments": [Target(Fulfilment, _same("shipment_number", "so_number", "sku", "fulfilled_qty", "shipped_at",
                                             "warehouse"), ("shipment_number", "sku"), (("warehouse", "MAIN"),))],
    "invoices": [Target(Invoice, _same("invoice_number", "invoice_type", "counterparty_code", "reference_number",
                                       "invoice_date", "due_date", "amount", "currency"), ("invoice_number",))],
    "payments": [Target(Payment, _same("payment_number", "invoice_number", "payment_date", "amount", "direction",
                                       "currency"), ("payment_number",))],
    "inventory_snapshot": [Target(InventorySnapshot, _same("sku", "warehouse", "on_hand_qty", "as_of"),
                                  ("sku", "warehouse", "as_of"), (("warehouse", "MAIN"),))],
    "cash_balance": [Target(CashBalance, _same("as_of", "amount", "min_cash_reserve", "currency"), ("as_of",))],
    "event_log": [Target(ProcessEvent, _same("event_id", "case_id", "process", "activity", "timestamp", "resource",
                                             "object_type", "object_id", "sku", "quantity", "amount",
                                             "matching_policy"), ("event_id",))],
}

# Business-key column used when another template references this kind.
REFERENCE_KEYS: dict[str, tuple[type, str]] = {
    "suppliers": (Supplier, "code"),
    "customers": (Customer, "code"),
    "products": (Product, "sku"),
    "purchase_orders": (PurchaseOrder, "po_number"),
    "sales_orders": (SalesOrder, "so_number"),
    "invoices": (Invoice, "invoice_number"),
}

ENTITY_MODELS: dict[str, type] = {
    "suppliers": Supplier, "customers": Customer, "products": Product, "purchase_orders": PurchaseOrder,
    "purchase_order_lines": PurchaseOrderLine, "goods_receipts": GoodsReceipt, "sales_orders": SalesOrder,
    "sales_order_lines": SalesOrderLine, "fulfilments": Fulfilment, "invoices": Invoice, "payments": Payment,
    "inventory_snapshots": InventorySnapshot, "cash_balances": CashBalance, "process_events": ProcessEvent,
}


def known_keys(db: Session, org_id: uuid.UUID, kinds: set[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for kind in kinds:
        if kind in REFERENCE_KEYS:
            model, col = REFERENCE_KEYS[kind]
            out[kind] = set(db.scalars(select(getattr(model, col)).where(model.organization_id == org_id)).all())
    return out


def invoice_types(db: Session, org_id: uuid.UUID) -> dict[str, str]:
    rows = db.execute(select(Invoice.invoice_number, Invoice.invoice_type).where(Invoice.organization_id == org_id))
    return {n: t for n, t in rows}


def _to_python(spec_type: str, v: Any) -> Any:
    if v is None:
        return None
    if spec_type == "decimal":
        return Decimal(v)
    if spec_type == "date":
        return date.fromisoformat(v)
    if spec_type == "datetime":
        return datetime.fromisoformat(v)
    return v


def commit_rows(
    db: Session,
    template: Template,
    org_id: uuid.UUID,
    version_id: uuid.UUID,
    rows: list[tuple[int, dict[str, Any]]],
    *,
    is_synthetic: bool,
) -> dict[str, dict[str, int]]:
    """Upsert accepted normalized rows; returns created/updated counts per entity table."""
    types = {f.name: f.type for f in template.fields}
    stats: dict[str, dict[str, int]] = {}
    for target in TARGETS[template.kind]:
        model = target.model
        existing = {tuple(getattr(o, k) for k in target.key): o
                    for o in db.scalars(select(model).where(model.organization_id == org_id)).all()}
        created = updated = 0
        touched: set[tuple] = set()
        for row_number, norm in rows:
            values = {col: _to_python(types[fld], norm.get(fld)) for fld, col in target.fields.items()}
            for col, default in target.defaults:
                if values.get(col) is None:
                    values[col] = default
            key = tuple(values[k] for k in target.key)
            if key in touched:  # e.g. PO header repeated on every line: first line wins (header_conflict checked)
                continue
            touched.add(key)
            obj = existing.get(key)
            if obj is None:
                obj = model(organization_id=org_id, **values)
                db.add(obj)
                existing[key] = obj
                created += 1
            else:
                for col, v in values.items():
                    setattr(obj, col, v)
                updated += 1
            obj.source_version_id = version_id
            obj.source_row = row_number
            obj.is_synthetic = is_synthetic
        stats[model.__tablename__] = {"created": created, "updated": updated}
    return stats
