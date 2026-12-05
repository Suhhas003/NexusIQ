"""What an organization's committed data is made of: real, synthetic, or a mix.

Every record keeps its own ``is_synthetic`` flag, and anything built on synthetic rows stays flagged. That flag alone
cannot tell a fully generated demo company from an organization whose sales are real but whose finance side was
rebuilt under assumptions (``adapters complete``). This module names the mix, so screens and reports can say
"Real sales + rebuilt finance" instead of a bare "Synthetic data".
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dataset, DatasetVersion

SALES_SIDE = {"products", "customers", "sales_orders"}
FINANCE_SIDE = {"suppliers", "purchase_orders", "goods_receipts", "fulfilments", "invoices", "payments",
                "inventory_snapshot", "cash_balance"}

TEXT = {
    "empty": "No data yet",
    "real": "Real data",
    "synthetic": "Synthetic data",
    "real_sales_rebuilt_finance": "Real sales + rebuilt finance",
    "mixed": "Mixed real and synthetic data",
}
REPORT_LABEL = {
    "real": "OBSERVED_DATA",
    "synthetic": "SYNTHETIC",
    "real_sales_rebuilt_finance": "REAL_SALES_REBUILT_FINANCE",
    "mixed": "MIXED_REAL_AND_SYNTHETIC",
}
DETAIL = {
    "real_sales_rebuilt_finance": "Products, customers, sales orders and prices are real. Suppliers, purchasing, "
                                  "stock, shipments, invoices, payments and cash were rebuilt from those sales under "
                                  "stated assumptions, so financial figures are not the real firm's.",
    "mixed": "Some datasets are real and some synthetic; results built on both are flagged synthetic.",
    "synthetic": "All data was generated; nothing here is a real business result.",
}


def classify(real: set[str], synthetic: set[str]) -> str:
    if not real and not synthetic:
        return "empty"
    if not synthetic:
        return "real"
    if not real:
        return "synthetic"
    if "sales_orders" in real and real <= SALES_SIDE | {"event_log"} and synthetic & FINANCE_SIDE:
        return "real_sales_rebuilt_finance"
    return "mixed"


def data_mix(db: Session, org_id: uuid.UUID) -> dict:
    """The kinds of committed data, split into real and synthetic, and the resulting label."""
    rows = db.execute(select(Dataset.kind, Dataset.is_synthetic).where(
        Dataset.organization_id == org_id,
        Dataset.id.in_(select(DatasetVersion.dataset_id).where(DatasetVersion.organization_id == org_id,
                                                               DatasetVersion.status == "committed")))).all()
    real = {k for k, s in rows if not s}
    synth = {k for k, s in rows if s}
    label = classify(real, synth)
    return {"label": label, "text": TEXT[label], "detail": DETAIL.get(label), "real_kinds": sorted(real),
            "synthetic_kinds": sorted(synth)}


def report_label(db: Session, org_id: uuid.UUID, synthetic: bool | None) -> str | None:
    """The data label printed on reports: the organization's mix when the report rests on synthetic rows."""
    if synthetic is None:
        return None
    if not synthetic:
        return REPORT_LABEL["real"]
    label = data_mix(db, org_id)["label"]
    return REPORT_LABEL.get(label if label != "real" else "synthetic", "SYNTHETIC")
