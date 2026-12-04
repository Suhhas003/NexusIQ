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
from app.models.decision import Approval, Decision, ExecutionEvent, OutcomeEvaluation
from app.models.evidence import DecisionRequest, EvidenceSnapshot, EvidenceSubmission
from app.models.intervention import Intervention, InterventionEstimate, ModelRun
from app.models.plan import Plan, PlanAction, PlanAlternative, ScenarioRun
from app.models.finance import JournalEntry, LedgerPosting, ReconciliationException, ReconciliationRun
from app.models.data import Dataset, DatasetVersion, DataLineage, DataQualityIssue, Job, RawRow
from app.models.identity import AuditLog, Membership, Organization, User

__all__ = [
    "Approval", "AuditLog", "CashBalance", "Customer", "DataLineage", "DataQualityIssue", "Dataset", "DatasetVersion", "Decision", "DecisionRequest", "ExecutionEvent", "OutcomeEvaluation", "EvidenceSnapshot",
    "EvidenceSubmission", "Intervention", "InterventionEstimate", "ModelRun",
    "Fulfilment", "GoodsReceipt", "InventorySnapshot", "Invoice", "Job", "JournalEntry", "LedgerPosting", "Membership", "Organization", "Payment",
    "Plan", "PlanAction", "PlanAlternative", "ProcessEvent", "Product", "PurchaseOrder", "PurchaseOrderLine", "RawRow", "ReconciliationException", "ReconciliationRun", "SalesOrder", "SalesOrderLine",
    "ScenarioRun", "Supplier", "User",
]
