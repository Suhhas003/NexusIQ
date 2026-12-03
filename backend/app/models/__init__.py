"""Import every model module here so Alembic autogenerate and metadata.create_all see all tables."""

from app.models.business import (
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
from app.models.data import Dataset, DatasetVersion, DataLineage, DataQualityIssue, Job, RawRow
from app.models.identity import AuditLog, Membership, Organization, User

__all__ = [
    "AuditLog", "CashBalance", "Customer", "DataLineage", "DataQualityIssue", "Dataset", "DatasetVersion",
    "Fulfilment", "GoodsReceipt", "InventorySnapshot", "Invoice", "Job", "Membership", "Organization", "Payment",
    "ProcessEvent", "Product", "PurchaseOrder", "PurchaseOrderLine", "RawRow", "SalesOrder", "SalesOrderLine",
    "Supplier", "User",
]
