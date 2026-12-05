# C1: Financially reconciled business process graph

Phase 3 turns the committed P2P/O2C records into a reconciled business state. A **reconciliation run** (`POST /api/v1/reconciliation/runs`) is a deterministic function of the committed dataset versions. Its `data_fingerprint` is the SHA-256 of the sorted version ids. If data is committed after a run, the run is shown as **stale**.

Code: `backend/app/services/c1/` (`state.py`, `ledger.py`, `reconcile.py`, `process.py`, `graph.py`, `run.py`).

## Posting rules

Every business event becomes exactly one balanced journal entry. Inventory is valued at **standard cost** (`products.unit_cost`).

| Event | Rule | Debit | Credit |
|---|---|---|---|
| Opening cash snapshot | OPEN_CASH | 1000 Cash | 3000 Opening equity |
| Opening inventory snapshot | OPEN_INV | 1200 Inventory (qty × std) | 3000 Opening equity |
| Goods receipt | GR | 1200 Inventory (qty × std); 5100 PPV if PO price > std | 2100 GRNI (qty × PO price); 5100 if PO price < std |
| Supplier invoice | AP_INV | 2100 GRNI | 2000 Accounts payable |
| Supplier payment | AP_PAY | 2000 AP (1300 if the invoice is unknown) | 1000 Cash |
| Shipment | SHIP | 5000 COGS (qty × std) | 1200 Inventory |
| Sales invoice | AR_INV | 1100 Accounts receivable | 4000 Revenue |
| Customer payment | AR_PAY | 1000 Cash | 1100 AR (2200 if the invoice is unknown) |

Conventions:
- **Dates.** Entries are dated on the local date of the event, in the organization's timezone.
- **Snapshots.** An inventory or cash snapshot is the position at the *start* of its `as_of` date.
- **Period.** The period runs from the first snapshot date up to, but not including, the last snapshot date. Movements in that range roll the opening snapshot forward to the closing one.
- **Opening entries.** These are dated the day before the period starts, as balances at the close of that day.
- **Events outside the period** are reported as findings and are not posted.
- **Unknown SKUs.** A movement for a SKU that is not in the product master cannot be valued. It is reported and not posted.

**Ledger invariants (tested):**
- Every entry balances.
- The trial balance balances.
- The ledger cash balance equals the cash roll-forward.
- The ledger inventory balance equals the rolled-forward stock valued at standard cost.

## Reconciliation checks

Findings are reported with evidence and never auto-corrected. Severities are `error` (books or documents disagree), `warning` (needs attention) and `info` (context).

| Check | Codes |
|---|---|
| ledger_balance | `unbalanced_entry` |
| inventory_rollforward | `inventory_mismatch` (opening + receipts − shipments ≠ counted closing), `missing_snapshot`, `insufficient_snapshots` |
| cash_rollforward | `cash_mismatch`, `below_min_cash` (daily cash under the minimum reserve) |
| three_way_match | `price_variance` (invoiced > received value at PO price, beyond the larger of 1.00 and 0.5 %), `receipt_without_po`, `receipt_sku_not_on_po`, `invoice_without_po`, `over_receipt`, `open_purchase_orders` (info) |
| order_to_cash | `billing_variance`, `shipment_without_order`, `invoice_without_order`, `over_shipment`, `unbilled_shipments`, `open_sales_orders` (info) |
| payments | `unapplied_payment`, `overpayment`, `overdue_receivable`, `overdue_payable` (per counterparty, at the period end) |
| process_conformance | `precedence_violation` (a step happened before, or without, its required predecessor; for P2P, as the case's matching policy requires) |
| posting | `before_period`, `after_period`, `unvalued_movement` |

Supplier invoices carry no quantities. Three-way match therefore compares the invoiced **amount** with the received **quantity valued at PO prices**. `discount_pct` on sales order lines is a fraction (0.1 = 10 %).

## Process reconstruction

- **Ordering.** Events are ordered by (timestamp, activity rank in the reference model, event id).
- **Discovery.** PM4Py discovers variants and the directly-follows graph, with transition frequency and mean waiting time, for each process.
- **Reference models:**
  - P2P: Create Purchase Order → Record Goods Receipt → Receive Supplier Invoice → Pay Supplier Invoice.
  - O2C: Create Sales Order → Ship Goods → Issue Sales Invoice → Receive Customer Payment.
- **In-progress cases.** A case that ends early because it was still in progress at the end of the data is not a violation.

The run also records observed behaviour as evidence for later phases. These are descriptive statistics, not forecasts:
- **Suppliers:** observed lead time (first receipt minus order date), on-time rate and partial-delivery rate, shown next to the declared terms.
- **Customers:** days to pay and days late.

## Dependency graph

The graph is a NetworkX `MultiDiGraph` built from the committed records and cached per data fingerprint. Node ids are `<type>:<key>`, for example `supplier:SUP-03`.

Edges point in the direction an effect travels:

| Edge | From → To |
|---|---|
| `supplies` | supplier → purchase_order |
| `orders` | purchase_order → product |
| `received` | purchase_order → goods_receipt |
| `stocks` | goods_receipt → product |
| `consumed` | product → fulfilment |
| `places` | customer → sales_order |
| `fulfilled` | sales_order → fulfilment |
| `invoiced` | order → invoice |
| `paid` | invoice → payment |
| `posted_to` | invoice/payment → account |
| `depends_on` | product → product (substitute / complement) |

Objects that are referenced but do not exist are kept as nodes flagged `missing`. `GET /graph/impact` lists the downstream objects within N hops and sums the open payables and receivables it reaches. That sum shows what is connected; it is not a loss forecast.

## Expected result on the synthetic demo (seed 42)

The error-level exceptions are exactly the injected problems:

| Code | Object | Detail |
|---|---|---|
| `receipt_without_po` | GRN-99999 | — |
| `inventory_mismatch` | SKU-D | −40 units; the unmatched receipt is not in the stock count |
| `price_variance` | PO-00015 | Invoice AP-00218 is 6 % above the received value |

Other results:
- The cash roll-forward matches to the paisa.
- The slow-paying customers CUST-006 and CUST-012 appear as overdue receivables.
- SUP-03's lead time is undeclared but observed.

`tests/test_c1_api.py` asserts all of this.

## Process conformance and matching policies

Conformance checks the order of the reference steps in each case: a step must not happen before, or without, its
required predecessor. O2C cases use the O2C reference process. A P2P case is checked against its invoice matching
policy when the event log gives one (`matching_policy`, optional), and against the reference process (three-way
match, invoice after goods receipt) when it does not.

| Policy | Required order |
|---|---|
| THREE_WAY_AFTER_GR (and no policy) | order → goods receipt → invoice → payment |
| THREE_WAY_BEFORE_GR | order before goods receipt and before invoice; payment after both goods receipt and invoice. The invoice may come before the goods receipt. |
| TWO_WAY | order → invoice → payment; no goods receipt expected |
| CONSIGNMENT | order → goods receipt; invoices are periodic settlements, not per item, so they are not checked |

Findings name the policy they were checked against, and the process summary counts cases per policy. On the real BPI
2019 log (E8 in [EXPERIMENTS.md](EXPERIMENTS.md)) this took the share of flags that are violations of the item's own
policy from 3.1 % (one reference process for every item) to 91.7 %, with all 11 real violations still found.
