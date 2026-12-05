# NexusIQ data templates and validation rules

This is the contract for the Business Data Hub (Phase 2). Every CSV/XLSX upload is mapped to one of the
templates below. Field tables are generated from `backend/app/services/ingestion/templates.py`, so they match the code.

## Pipeline

1. **Upload.** Accepted formats are CSV (UTF-8 with or without BOM, or Windows-1252; `,` `;` tab or `|` delimiter) and XLSX (first sheet).
   - Limits: 20 MB (`MAX_UPLOAD_MB`), 200,000 rows, 200 columns.
   - Uploads are rejected for blank or duplicate headers, or rows with more values than headers.
   - Identical file bytes uploaded again to the same dataset are refused (`409 duplicate_upload`). The response links to the existing version.
2. **Store raw.** Each row is stored exactly as received, as strings, with its row number (1 = first data row).
3. **Map.** Source columns are matched to template fields by normalised name and known synonyms. The mapping can be edited.
   - Validation runs only once every required field is mapped.
   - Unmapped source columns stay in the raw rows but are not imported.
4. **Validate.** Each row gets typed, normalised values and a list of issues.
   - **Errors** reject the row. It is kept with its reasons but never committed.
   - **Warnings** keep the row and flag it as an exception.
5. **Commit.** A background job commits the version.
   - It re-validates first, because reference checks depend on what has been committed since.
   - It then upserts accepted rows by business key, in dependency order.
   - Every record stores `source_version_id`, `source_row` and `is_synthetic`.
   - A newer version updates records with the same key. Older versions keep their rows, issues and lineage.
6. **Lineage.** Each version records its steps in order: parsed, mapping_suggested / mapping_set, validated, committed. Each step has details.

References between objects (PO → supplier, receipt → PO, payment → invoice, …) are stored as **business keys, not foreign keys**.
As a result, a goods receipt for an unknown PO is still committed and stays visible as a reconciliation exception, instead of being silently dropped.

## Value rules

| Type | Accepted | Normalised to |
|---|---|---|
| `str` | any text, trimmed; max length per field (default 200) | trimmed text |
| `int` | `12`, `1,200` (valid thousands grouping only), `12.0` | integer |
| `decimal` | `1250.5`, `1,25,000.50` (Indian or Western grouping); `.` is the decimal point | string with 4 decimal places |
| `date` | ISO `YYYY-MM-DD`; a midnight time part (Excel export) is accepted | `YYYY-MM-DD` |
| `datetime` | ISO 8601; values without an offset are read in the organization's timezone | UTC ISO timestamp |
| `enum` | listed choices, case-insensitive | upper-case choice |
| `currency` | must equal the organization base currency; missing → base currency (file-level warning) | ISO code |

Ambiguous formats such as `01/09/2026` or `1.200,50` are **rejected rather than guessed**.
There is no FX conversion in the MVP.

## Issue codes

| Code | Severity | Meaning |
|---|---|---|
| `missing_required` | error | Required field is blank |
| `invalid_number`, `invalid_integer` | error | Not a valid number / whole number |
| `invalid_date`, `invalid_datetime` | error | Not ISO date / datetime |
| `invalid_choice` | error | Value not among allowed choices |
| `out_of_range` | error | Below minimum / above maximum |
| `too_long` | error | Text longer than allowed |
| `currency_mismatch` | error | Currency differs from the organization base currency |
| `duplicate_key` | error | Business key repeated within the file (later occurrence rejected) |
| `header_conflict` | error | Lines of one PO/SO disagree on header values (supplier/customer, date, …) |
| `due_before_invoice` | error | Invoice due date earlier than invoice date |
| `direction_mismatch` | error | Payment direction contradicts the invoice type (AP → OUT, AR → IN) |
| `unmatched_reference` | warning | Referenced object (supplier, PO, invoice, …) not committed yet |
| `promised_before_order` | warning | Promised/requested date earlier than order date |
| `negative_stock` | warning | Negative on-hand quantity in an inventory snapshot |
| `currency_defaulted` | warning (file) | No currency column mapped; base currency assumed |

Event-log rows without an `event_id` get a deterministic id derived from case, activity and timestamp.
Re-importing the same events therefore does not duplicate them.

## Synthetic data

`POST /api/v1/demo/abc-retail` generates the **synthetic** ABC Retail company (`backend/app/services/synthetic/abc_retail.py`, seed 42 by default).
It loads the data through this same pipeline, and every dataset and record is flagged `is_synthetic`.

The data contains deliberately injected problems:

| Injected problem | How it surfaces |
|---|---|
| SUP-03 has no lead time, payment terms or capacity | Kept as missing |
| GRN-99999 references a non-existent PO-99999 | `unmatched_reference` warning, record retained |
| PAY-00006 appears twice | `duplicate_key`; second row rejected |
| AP-00218 is billed 6% above the PO unit cost | Price variance; detected by reconciliation in Phase 3 |

The promotion effects on SKU-A/B/C are **generated by construction** (own +45%, substitute −25%, complement +30% in promo weeks 2, 3, 7 and 8).
They exist so that causal estimates in Phase 5 can be checked against a known truth. They are not empirical findings.

## Templates (in commit order)

### `suppliers` — Suppliers (MASTER)

Supplier master data incl. lead time, payment terms and capacity.

Business key: `supplier_code`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `supplier_code` | str | yes |  | supplier_id, vendor_id, vendor_code, supplier | Your supplier identifier |
| `name` | str | yes |  | supplier_name, vendor_name |  |
| `lead_time_days` | int |  | ≥ 0, ≤ 365 | lead_time, leadtime_days | Typical days from PO to receipt |
| `payment_terms_days` | int |  | ≥ 0, ≤ 365 | payment_terms, terms_days | Days from invoice to payment due |
| `capacity_per_week` | decimal |  | ≥ 0 | weekly_capacity, capacity | Max units the supplier can deliver per week |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `customers` — Customers (MASTER)

Customer master data.

Business key: `customer_code`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `customer_code` | str | yes |  | customer_id, client_id, customer |  |
| `name` | str | yes |  | customer_name |  |
| `segment` | str |  |  | customer_segment |  |
| `region` | str |  |  |  |  |
| `payment_terms_days` | int |  | ≥ 0, ≤ 365 | payment_terms, terms_days |  |

### `products` — Products (MASTER)

Product catalogue with cost, price and substitute/complement links.

Business key: `sku`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `sku` | str | yes |  | product_id, item_id, item_code, product_code |  |
| `name` | str | yes |  | product_name, item_name, description |  |
| `category` | str |  |  |  |  |
| `unit_cost` | decimal | yes | ≥ 0 | cost, purchase_price |  |
| `unit_price` | decimal | yes | ≥ 0 | price, selling_price, sale_price |  |
| `uom` | str |  |  | unit, unit_of_measure |  |
| `substitute_sku` | str |  |  | substitute | SKU that customers may buy instead (cannibalisation) |
| `complement_sku` | str |  |  | complement | SKU usually bought together |

### `cash_balance` — Cash balance (FINANCE)

Bank/cash balance and minimum cash reserve at a date.

Business key: `as_of`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `as_of` | date | yes |  | date |  |
| `amount` | decimal | yes |  | balance, cash |  |
| `min_cash_reserve` | decimal |  | ≥ 0 | minimum_cash, min_cash |  |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `inventory_snapshot` — Inventory snapshot (MASTER)

On-hand stock per SKU and warehouse at a date.

Business key: `sku + warehouse + as_of`  
References (unmatched → warning): `sku` → products.sku

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `sku` | str | yes |  | product_id, item_id |  |
| `warehouse` | str |  |  | warehouse_id, location |  |
| `on_hand_qty` | decimal | yes |  | on_hand, quantity, qty, stock |  |
| `as_of` | date | yes |  | date, snapshot_date |  |

### `purchase_orders` — Purchase order lines (P2P)

One row per PO line (P2P).

Business key: `po_number + sku`  
References (unmatched → warning): `supplier_code` → suppliers.supplier_code, `sku` → products.sku

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `po_number` | str | yes |  | po_id, purchase_order_id, purchase_order, po |  |
| `supplier_code` | str | yes |  | supplier_id, vendor_id, supplier |  |
| `sku` | str | yes |  | product_id, item_id, item_code |  |
| `ordered_qty` | decimal | yes | ≥ 0.0001 | quantity, qty, order_qty |  |
| `unit_cost` | decimal | yes | ≥ 0 | cost, price, unit_price |  |
| `order_date` | date | yes |  | po_date, date |  |
| `promised_date` | date |  |  | expected_date, delivery_date, due_date |  |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `goods_receipts` — Goods receipts (P2P)

Received quantities against purchase orders.

Business key: `receipt_number + sku`  
References (unmatched → warning): `po_number` → purchase_orders.po_number, `sku` → products.sku

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `receipt_number` | str | yes |  | receipt_id, grn, grn_number |  |
| `po_number` | str | yes |  | po_id, purchase_order_id, po |  |
| `sku` | str | yes |  | product_id, item_id |  |
| `received_qty` | decimal | yes | ≥ 0.0001 | quantity, qty |  |
| `received_at` | datetime | yes |  | received_date, receipt_date, date |  |
| `warehouse` | str |  |  | warehouse_id, location |  |

### `sales_orders` — Sales order lines (O2C)

One row per customer order line (O2C).

Business key: `so_number + sku`  
References (unmatched → warning): `customer_code` → customers.customer_code, `sku` → products.sku

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `so_number` | str | yes |  | so_id, sales_order_id, order_id, order_number |  |
| `customer_code` | str | yes |  | customer_id, customer |  |
| `sku` | str | yes |  | product_id, item_id |  |
| `quantity` | decimal | yes | ≥ 0.0001 | qty, ordered_qty |  |
| `unit_price` | decimal | yes | ≥ 0 | price |  |
| `discount_pct` | decimal |  | ≥ 0, ≤ 1 | discount | Fraction 0-1 (0.1 = 10 %) |
| `order_date` | date | yes |  | date |  |
| `promised_date` | date |  |  | delivery_date, due_date |  |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `fulfilments` — Fulfilments / shipments (O2C)

Shipped quantities against sales orders.

Business key: `shipment_number + sku`  
References (unmatched → warning): `so_number` → sales_orders.so_number, `sku` → products.sku

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `shipment_number` | str | yes |  | shipment_id, delivery_id |  |
| `so_number` | str | yes |  | so_id, sales_order_id, order_id |  |
| `sku` | str | yes |  | product_id, item_id |  |
| `fulfilled_qty` | decimal | yes | ≥ 0.0001 | quantity, qty, shipped_qty |  |
| `shipped_at` | datetime | yes |  | shipped_date, ship_date, date |  |
| `warehouse` | str |  |  | warehouse_id |  |

### `invoices` — Invoices (AP and AR) (FINANCE)

Supplier invoices (AP, reference = PO number) and sales invoices (AR, reference = SO number).

Business key: `invoice_number`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `invoice_number` | str | yes |  | invoice_id, invoice_no |  |
| `invoice_type` | enum | yes | AP \| AR | type | AP = supplier invoice, AR = sales invoice |
| `counterparty_code` | str | yes |  | counterparty_id, party_id | Supplier code (AP) or customer code (AR) |
| `reference_number` | str | yes |  | reference, order_number, po_or_so | PO number (AP) or SO number (AR) |
| `invoice_date` | date | yes |  | date |  |
| `due_date` | date | yes |  |  |  |
| `amount` | decimal | yes | ≥ 0 | total, invoice_amount |  |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `payments` — Payments (FINANCE)

Cash paid to suppliers (OUT) and collected from customers (IN).

Business key: `payment_number`  
References (unmatched → warning): `invoice_number` → invoices.invoice_number

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `payment_number` | str | yes |  | payment_id |  |
| `invoice_number` | str | yes |  | invoice_id, invoice |  |
| `payment_date` | date | yes |  | date, paid_on |  |
| `amount` | decimal | yes | ≥ 0.0001 |  |  |
| `direction` | enum | yes | IN \| OUT |  | IN = collection from customer, OUT = payment to supplier |
| `currency` | str |  |  | ccy, currency_code | ISO-4217 code; must equal the organization's base currency (no FX in MVP) |

### `event_log` — Process event log (EVENTS)

Timestamped P2P/O2C activities (case_id, activity, timestamp) linked to business objects.

Business key: `event_id`

| Field | Type | Required | Rules | Also recognised as | Meaning |
|---|---|---|---|---|---|
| `case_id` | str | yes |  | case, case:concept:name, trace_id |  |
| `activity` | str | yes |  | concept:name, activity_name, event |  |
| `timestamp` | datetime | yes |  | time:timestamp, event_time, time |  |
| `event_id` | str |  |  |  | Stable event id; derived from case/activity/time if absent |
| `process` | enum |  | P2P \| O2C \| OTHER | process_type |  |
| `resource` | str |  |  | org:resource, user, actor |  |
| `object_type` | str |  |  | business_object_type |  |
| `object_id` | str |  |  | business_object_id |  |
| `sku` | str |  |  | product_id |  |
| `quantity` | decimal |  |  | qty |  |
| `amount` | decimal |  |  |  |  |
| `matching_policy` | enum |  | THREE_WAY_AFTER_GR \| THREE_WAY_BEFORE_GR \| TWO_WAY \| CONSIGNMENT | match_policy, matching_type | P2P only: the case's invoice matching policy. Conformance checks the order the policy requires; blank means the standard three-way match with the invoice after the goods receipt. |

