"""Load an organization's committed P2P/O2C records into one in-memory snapshot.

Every C1 computation (posting, reconciliation, process mining, graph) is a pure function of this snapshot, so a run
is reproducible from `data_fingerprint` (the committed dataset versions it was built from).
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CashBalance,
    Customer,
    DatasetVersion,
    Fulfilment,
    GoodsReceipt,
    InventorySnapshot,
    Invoice,
    Organization,
    Payment,
    ProcessEvent,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    SalesOrder,
    SalesOrderLine,
    Supplier,
)

ZERO = Decimal("0")
CENT = Decimal("0.01")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT)


@dataclass
class State:
    org_id: object
    currency: str
    tz: ZoneInfo
    suppliers: list = field(default_factory=list)
    customers: list = field(default_factory=list)
    products: list = field(default_factory=list)
    purchase_orders: list = field(default_factory=list)
    po_lines: list = field(default_factory=list)
    receipts: list = field(default_factory=list)
    sales_orders: list = field(default_factory=list)
    so_lines: list = field(default_factory=list)
    fulfilments: list = field(default_factory=list)
    invoices: list = field(default_factory=list)
    payments: list = field(default_factory=list)
    inventory: list = field(default_factory=list)
    cash: list = field(default_factory=list)
    events: list = field(default_factory=list)
    source_versions: list[str] = field(default_factory=list)
    is_synthetic: bool = False

    def local_date(self, ts: datetime) -> date:
        return ts.astimezone(self.tz).date()

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256("|".join(sorted(self.source_versions)).encode()).hexdigest()

    # lookups -------------------------------------------------------------
    def product_map(self) -> dict:
        return {p.sku: p for p in self.products}

    def po_map(self) -> dict:
        return {p.po_number: p for p in self.purchase_orders}

    def so_map(self) -> dict:
        return {s.so_number: s for s in self.sales_orders}

    def invoice_map(self) -> dict:
        return {i.invoice_number: i for i in self.invoices}

    def record_count(self) -> int:
        return sum(len(getattr(self, k)) for k in (
            "suppliers", "customers", "products", "purchase_orders", "po_lines", "receipts", "sales_orders",
            "so_lines", "fulfilments", "invoices", "payments", "inventory", "cash", "events"))


def _all(db: Session, model, org_id, *order):
    return list(db.scalars(select(model).where(model.organization_id == org_id).order_by(*order)).all())


def load_state(db: Session, org: Organization) -> State:
    s = State(org_id=org.id, currency=org.base_currency, tz=ZoneInfo(org.timezone))
    s.suppliers = _all(db, Supplier, org.id, Supplier.code)
    s.customers = _all(db, Customer, org.id, Customer.code)
    s.products = _all(db, Product, org.id, Product.sku)
    s.purchase_orders = _all(db, PurchaseOrder, org.id, PurchaseOrder.po_number)
    s.po_lines = _all(db, PurchaseOrderLine, org.id, PurchaseOrderLine.po_number, PurchaseOrderLine.sku)
    s.receipts = _all(db, GoodsReceipt, org.id, GoodsReceipt.received_at, GoodsReceipt.receipt_number,
                      GoodsReceipt.sku)
    s.sales_orders = _all(db, SalesOrder, org.id, SalesOrder.so_number)
    s.so_lines = _all(db, SalesOrderLine, org.id, SalesOrderLine.so_number, SalesOrderLine.sku)
    s.fulfilments = _all(db, Fulfilment, org.id, Fulfilment.shipped_at, Fulfilment.shipment_number, Fulfilment.sku)
    s.invoices = _all(db, Invoice, org.id, Invoice.invoice_date, Invoice.invoice_number)
    s.payments = _all(db, Payment, org.id, Payment.payment_date, Payment.payment_number)
    s.inventory = _all(db, InventorySnapshot, org.id, InventorySnapshot.as_of, InventorySnapshot.sku,
                       InventorySnapshot.warehouse)
    s.cash = _all(db, CashBalance, org.id, CashBalance.as_of)
    s.events = _all(db, ProcessEvent, org.id, ProcessEvent.timestamp, ProcessEvent.event_id)
    s.source_versions = [str(v) for v in db.scalars(
        select(DatasetVersion.id).where(DatasetVersion.organization_id == org.id,
                                        DatasetVersion.status == "committed")).all()]
    rows = [r for k in ("suppliers", "customers", "products", "purchase_orders", "receipts", "sales_orders",
                        "fulfilments", "invoices", "payments", "inventory", "cash", "events") for r in getattr(s, k)]
    s.is_synthetic = bool(rows) and any(r.is_synthetic for r in rows)
    return s


def current_fingerprint(db: Session, org_id) -> str:
    ids = [str(v) for v in db.scalars(select(DatasetVersion.id).where(
        DatasetVersion.organization_id == org_id, DatasetVersion.status == "committed")).all()]
    return hashlib.sha256("|".join(sorted(ids)).encode()).hexdigest()
