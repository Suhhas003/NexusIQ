"""Phase 2 P2P / O2C business entities created from committed dataset versions.

Conventions (docs/IMPLEMENTATION_PLAN.md §4):
* Business keys (supplier code, PO number, SKU, ...) are stored as the organization's own identifiers and are
  unique per organization. Cross-entity references are stored as business keys, not foreign keys, so that a
  record whose counterpart is missing is *retained* and reported as an unmatched exception instead of being
  dropped ([DOC] §7.4).
* Money and quantities are Numeric(18, 4). Currency is explicit. Timestamps are timezone-aware UTC.
* Every row records the dataset version and source row it came from (row-level lineage) and whether it is
  synthetic.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.db.base import Base, IdMixin, utcnow

Money = Numeric(18, 4)
Qty = Numeric(18, 4)


class LineageMixin:
    @declared_attr
    def organization_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False)

    @declared_attr
    def source_version_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(Uuid, ForeignKey("dataset_versions.id", ondelete="SET NULL"), index=True, nullable=True)

    source_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class Supplier(IdMixin, LineageMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_suppliers_org_code"),)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity_per_week: Mapped[Decimal | None] = mapped_column(Qty, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)


class Customer(IdMixin, LineageMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("organization_id", "code", name="uq_customers_org_code"),)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    segment: Mapped[str | None] = mapped_column(String(100), nullable=True)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payment_terms_days: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Product(IdMixin, LineageMixin, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("organization_id", "sku", name="uq_products_org_sku"),)
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    unit_cost: Mapped[Decimal] = mapped_column(Money, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    uom: Mapped[str] = mapped_column(String(20), default="unit", nullable=False)
    substitute_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    complement_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)


class PurchaseOrder(IdMixin, LineageMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (UniqueConstraint("organization_id", "po_number", name="uq_purchase_orders_org_po"),)
    po_number: Mapped[str] = mapped_column(String(100), nullable=False)
    supplier_code: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    promised_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class PurchaseOrderLine(IdMixin, LineageMixin, Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (UniqueConstraint("organization_id", "po_number", "sku", name="uq_purchase_order_lines_org_po_sku"),)
    po_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    ordered_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Money, nullable=False)


class GoodsReceipt(IdMixin, LineageMixin, Base):
    __tablename__ = "goods_receipts"
    __table_args__ = (UniqueConstraint("organization_id", "receipt_number", "sku", name="uq_goods_receipts_org_receipt_sku"),)
    receipt_number: Mapped[str] = mapped_column(String(100), nullable=False)
    po_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    warehouse: Mapped[str] = mapped_column(String(100), default="MAIN", nullable=False)


class SalesOrder(IdMixin, LineageMixin, Base):
    __tablename__ = "sales_orders"
    __table_args__ = (UniqueConstraint("organization_id", "so_number", name="uq_sales_orders_org_so"),)
    so_number: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_code: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    promised_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class SalesOrderLine(IdMixin, LineageMixin, Base):
    __tablename__ = "sales_order_lines"
    __table_args__ = (UniqueConstraint("organization_id", "so_number", "sku", name="uq_sales_order_lines_org_so_sku"),)
    so_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Money, nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"), nullable=False)


class Fulfilment(IdMixin, LineageMixin, Base):
    __tablename__ = "fulfilments"
    __table_args__ = (UniqueConstraint("organization_id", "shipment_number", "sku", name="uq_fulfilments_org_shipment_sku"),)
    shipment_number: Mapped[str] = mapped_column(String(100), nullable=False)
    so_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    sku: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    fulfilled_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    shipped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    warehouse: Mapped[str] = mapped_column(String(100), default="MAIN", nullable=False)


class Invoice(IdMixin, LineageMixin, Base):
    """AP = supplier invoice (payable). AR = sales invoice (receivable)."""

    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("organization_id", "invoice_number", name="uq_invoices_org_invoice"),)
    invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    invoice_type: Mapped[str] = mapped_column(String(2), index=True, nullable=False)
    counterparty_code: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    reference_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)  # PO or SO number
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class Payment(IdMixin, LineageMixin, Base):
    """direction OUT = we pay a supplier; IN = a customer pays us."""

    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("organization_id", "payment_number", name="uq_payments_org_payment"),)
    payment_number: Mapped[str] = mapped_column(String(100), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class InventorySnapshot(IdMixin, LineageMixin, Base):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (UniqueConstraint("organization_id", "sku", "warehouse", "as_of", name="uq_inventory_snapshots_org_sku_wh_asof"),)
    sku: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    warehouse: Mapped[str] = mapped_column(String(100), default="MAIN", nullable=False)
    on_hand_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)


class CashBalance(IdMixin, LineageMixin, Base):
    __tablename__ = "cash_balances"
    __table_args__ = (UniqueConstraint("organization_id", "as_of", name="uq_cash_balances_org_asof"),)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    min_cash_reserve: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class ProcessEvent(IdMixin, LineageMixin, Base):
    """Event-log record (case_id / activity / timestamp) linked to a business object."""

    __tablename__ = "process_events"
    __table_args__ = (UniqueConstraint("organization_id", "event_id", name="uq_process_events_org_event"),)
    event_id: Mapped[str] = mapped_column(String(100), nullable=False)
    case_id: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    process: Mapped[str] = mapped_column(String(10), index=True, nullable=False)  # P2P | O2C | OTHER
    activity: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    resource: Mapped[str | None] = mapped_column(String(100), nullable=True)
    object_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    object_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Qty, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    # P2P matching policy of the case (THREE_WAY_AFTER_GR, THREE_WAY_BEFORE_GR, TWO_WAY, CONSIGNMENT); see c1.process
    matching_policy: Mapped[str | None] = mapped_column(String(30), nullable=True)
