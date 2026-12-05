"""Dataset templates: the typed contract each uploaded file is mapped onto.

A template lists target fields (type, required, bounds), the business key used for duplicate detection and
upserts, and cross-entity references that are checked against already-committed records. References that do not
resolve are *warnings* (the row is kept and flagged as an unmatched exception), never silent drops.
"""

from dataclasses import dataclass, field
from typing import Literal

FieldType = Literal["str", "int", "decimal", "date", "datetime", "enum"]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    type: FieldType
    required: bool = False
    description: str = ""
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    max_length: int = 200


@dataclass(frozen=True)
class Reference:
    field: str
    entity: str  # template kind of the referenced entity
    entity_field: str


@dataclass(frozen=True)
class Template:
    kind: str
    label: str
    process: Literal["P2P", "O2C", "MASTER", "FINANCE", "EVENTS"]
    description: str
    fields: tuple[FieldSpec, ...]
    key: tuple[str, ...]
    references: tuple[Reference, ...] = field(default_factory=tuple)

    @property
    def required_fields(self) -> list[str]:
        return [f.name for f in self.fields if f.required]

    def spec(self, name: str) -> FieldSpec:
        return next(f for f in self.fields if f.name == name)


F = FieldSpec
CUR = F("currency", "str", description="ISO-4217 code; must equal the organization's base currency (no FX in MVP)",
        synonyms=("ccy", "currency_code"), max_length=3)

TEMPLATES: dict[str, Template] = {t.kind: t for t in [
    Template(
        "suppliers", "Suppliers", "MASTER", "Supplier master data incl. lead time, payment terms and capacity.",
        (
            F("supplier_code", "str", True, "Your supplier identifier", synonyms=("supplier_id", "vendor_id", "vendor_code", "supplier")),
            F("name", "str", True, synonyms=("supplier_name", "vendor_name")),
            F("lead_time_days", "int", False, "Typical days from PO to receipt", min=0, max=365, synonyms=("lead_time", "leadtime_days")),
            F("payment_terms_days", "int", False, "Days from invoice to payment due", min=0, max=365, synonyms=("payment_terms", "terms_days")),
            F("capacity_per_week", "decimal", False, "Max units the supplier can deliver per week", min=0, synonyms=("weekly_capacity", "capacity")),
            CUR,
        ),
        key=("supplier_code",),
    ),
    Template(
        "customers", "Customers", "MASTER", "Customer master data.",
        (
            F("customer_code", "str", True, synonyms=("customer_id", "client_id", "customer")),
            F("name", "str", True, synonyms=("customer_name",)),
            F("segment", "str", synonyms=("customer_segment",)),
            F("region", "str"),
            F("payment_terms_days", "int", min=0, max=365, synonyms=("payment_terms", "terms_days")),
        ),
        key=("customer_code",),
    ),
    Template(
        "products", "Products", "MASTER", "Product catalogue with cost, price and substitute/complement links.",
        (
            F("sku", "str", True, synonyms=("product_id", "item_id", "item_code", "product_code")),
            F("name", "str", True, synonyms=("product_name", "item_name", "description")),
            F("category", "str"),
            F("unit_cost", "decimal", True, min=0, synonyms=("cost", "purchase_price")),
            F("unit_price", "decimal", True, min=0, synonyms=("price", "selling_price", "sale_price")),
            F("uom", "str", synonyms=("unit", "unit_of_measure"), max_length=20),
            F("substitute_sku", "str", description="SKU that customers may buy instead (cannibalisation)", synonyms=("substitute",)),
            F("complement_sku", "str", description="SKU usually bought together", synonyms=("complement",)),
        ),
        key=("sku",),
    ),
    Template(
        "purchase_orders", "Purchase order lines", "P2P", "One row per PO line (P2P).",
        (
            F("po_number", "str", True, synonyms=("po_id", "purchase_order_id", "purchase_order", "po")),
            F("supplier_code", "str", True, synonyms=("supplier_id", "vendor_id", "supplier")),
            F("sku", "str", True, synonyms=("product_id", "item_id", "item_code")),
            F("ordered_qty", "decimal", True, min=0.0001, synonyms=("quantity", "qty", "order_qty")),
            F("unit_cost", "decimal", True, min=0, synonyms=("cost", "price", "unit_price")),
            F("order_date", "date", True, synonyms=("po_date", "date")),
            F("promised_date", "date", synonyms=("expected_date", "delivery_date", "due_date")),
            CUR,
        ),
        key=("po_number", "sku"),
        references=(Reference("supplier_code", "suppliers", "supplier_code"), Reference("sku", "products", "sku")),
    ),
    Template(
        "goods_receipts", "Goods receipts", "P2P", "Received quantities against purchase orders.",
        (
            F("receipt_number", "str", True, synonyms=("receipt_id", "grn", "grn_number")),
            F("po_number", "str", True, synonyms=("po_id", "purchase_order_id", "po")),
            F("sku", "str", True, synonyms=("product_id", "item_id")),
            F("received_qty", "decimal", True, min=0.0001, synonyms=("quantity", "qty")),
            F("received_at", "datetime", True, synonyms=("received_date", "receipt_date", "date")),
            F("warehouse", "str", synonyms=("warehouse_id", "location")),
        ),
        key=("receipt_number", "sku"),
        references=(Reference("po_number", "purchase_orders", "po_number"), Reference("sku", "products", "sku")),
    ),
    Template(
        "sales_orders", "Sales order lines", "O2C", "One row per customer order line (O2C).",
        (
            F("so_number", "str", True, synonyms=("so_id", "sales_order_id", "order_id", "order_number")),
            F("customer_code", "str", True, synonyms=("customer_id", "customer")),
            F("sku", "str", True, synonyms=("product_id", "item_id")),
            F("quantity", "decimal", True, min=0.0001, synonyms=("qty", "ordered_qty")),
            F("unit_price", "decimal", True, min=0, synonyms=("price",)),
            F("discount_pct", "decimal", min=0, max=1, description="Fraction 0-1 (0.1 = 10 %)", synonyms=("discount",)),
            F("order_date", "date", True, synonyms=("date",)),
            F("promised_date", "date", synonyms=("delivery_date", "due_date")),
            CUR,
        ),
        key=("so_number", "sku"),
        references=(Reference("customer_code", "customers", "customer_code"), Reference("sku", "products", "sku")),
    ),
    Template(
        "fulfilments", "Fulfilments / shipments", "O2C", "Shipped quantities against sales orders.",
        (
            F("shipment_number", "str", True, synonyms=("shipment_id", "delivery_id")),
            F("so_number", "str", True, synonyms=("so_id", "sales_order_id", "order_id")),
            F("sku", "str", True, synonyms=("product_id", "item_id")),
            F("fulfilled_qty", "decimal", True, min=0.0001, synonyms=("quantity", "qty", "shipped_qty")),
            F("shipped_at", "datetime", True, synonyms=("shipped_date", "ship_date", "date")),
            F("warehouse", "str", synonyms=("warehouse_id",)),
        ),
        key=("shipment_number", "sku"),
        references=(Reference("so_number", "sales_orders", "so_number"), Reference("sku", "products", "sku")),
    ),
    Template(
        "invoices", "Invoices (AP and AR)", "FINANCE",
        "Supplier invoices (AP, reference = PO number) and sales invoices (AR, reference = SO number).",
        (
            F("invoice_number", "str", True, synonyms=("invoice_id", "invoice_no")),
            F("invoice_type", "enum", True, "AP = supplier invoice, AR = sales invoice", choices=("AP", "AR"), synonyms=("type",)),
            F("counterparty_code", "str", True, "Supplier code (AP) or customer code (AR)", synonyms=("counterparty_id", "party_id")),
            F("reference_number", "str", True, "PO number (AP) or SO number (AR)", synonyms=("reference", "order_number", "po_or_so")),
            F("invoice_date", "date", True, synonyms=("date",)),
            F("due_date", "date", True),
            F("amount", "decimal", True, min=0, synonyms=("total", "invoice_amount")),
            CUR,
        ),
        key=("invoice_number",),
    ),
    Template(
        "payments", "Payments", "FINANCE", "Cash paid to suppliers (OUT) and collected from customers (IN).",
        (
            F("payment_number", "str", True, synonyms=("payment_id",)),
            F("invoice_number", "str", True, synonyms=("invoice_id", "invoice")),
            F("payment_date", "date", True, synonyms=("date", "paid_on")),
            F("amount", "decimal", True, min=0.0001),
            F("direction", "enum", True, "IN = collection from customer, OUT = payment to supplier", choices=("IN", "OUT")),
            CUR,
        ),
        key=("payment_number",),
        references=(Reference("invoice_number", "invoices", "invoice_number"),),
    ),
    Template(
        "inventory_snapshot", "Inventory snapshot", "MASTER", "On-hand stock per SKU and warehouse at a date.",
        (
            F("sku", "str", True, synonyms=("product_id", "item_id")),
            F("warehouse", "str", synonyms=("warehouse_id", "location")),
            F("on_hand_qty", "decimal", True, synonyms=("on_hand", "quantity", "qty", "stock")),
            F("as_of", "date", True, synonyms=("date", "snapshot_date")),
        ),
        key=("sku", "warehouse", "as_of"),
        references=(Reference("sku", "products", "sku"),),
    ),
    Template(
        "cash_balance", "Cash balance", "FINANCE", "Bank/cash balance and minimum cash reserve at a date.",
        (
            F("as_of", "date", True, synonyms=("date",)),
            F("amount", "decimal", True, synonyms=("balance", "cash")),
            F("min_cash_reserve", "decimal", min=0, synonyms=("minimum_cash", "min_cash")),
            CUR,
        ),
        key=("as_of",),
    ),
    Template(
        "event_log", "Process event log", "EVENTS",
        "Timestamped P2P/O2C activities (case_id, activity, timestamp) linked to business objects.",
        (
            F("case_id", "str", True, synonyms=("case", "case:concept:name", "trace_id")),
            F("activity", "str", True, synonyms=("concept:name", "activity_name", "event")),
            F("timestamp", "datetime", True, synonyms=("time:timestamp", "event_time", "time")),
            F("event_id", "str", description="Stable event id; derived from case/activity/time if absent"),
            F("process", "enum", choices=("P2P", "O2C", "OTHER"), synonyms=("process_type",)),
            F("resource", "str", synonyms=("org:resource", "user", "actor")),
            F("object_type", "str", synonyms=("business_object_type",)),
            F("object_id", "str", synonyms=("business_object_id",)),
            F("sku", "str", synonyms=("product_id",)),
            F("quantity", "decimal", synonyms=("qty",)),
            F("amount", "decimal"),
            F("matching_policy", "enum", choices=("THREE_WAY_AFTER_GR", "THREE_WAY_BEFORE_GR", "TWO_WAY", "CONSIGNMENT"),
              synonyms=("match_policy", "matching_type"),
              description="P2P only: the case's invoice matching policy. Conformance checks the order the policy "
                          "requires; blank means the standard three-way match with the invoice after the goods "
                          "receipt."),
        ),
        key=("event_id",),
    ),
]}

# Commit order for multi-dataset loads (references point backwards in this list).
COMMIT_ORDER = ["suppliers", "customers", "products", "cash_balance", "inventory_snapshot", "purchase_orders",
                "goods_receipts", "sales_orders", "fulfilments", "invoices", "payments", "event_log"]


def get_template(kind: str) -> Template | None:
    return TEMPLATES.get(kind)
