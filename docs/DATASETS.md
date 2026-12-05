# Public datasets

NexusIQ is evaluated on real public data as well as on the synthetic ABC Retail company. Public datasets are never
committed to this repository. They are downloaded to the git-ignored `data/external/`. Adapters convert them into
NexusIQ template CSVs in the git-ignored `data/converted/`, and these files then enter through the normal Business
Data Hub pipeline: upload, mapping, row validation and commit.

The synthetic company stays in use where ground truth is needed: C3 causal effects are known by construction there,
and are unknown in public data.

## Datasets

| Dataset | Source | Licence | Content | Used for |
|---|---|---|---|---|
| **Olist** Brazilian E-Commerce | [Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) | CC BY-NC-SA 4.0 | 99,441 marketplace orders 2016–2018 (BRL) with items, shipments, payments | Full O2C: C1 reconciliation, process mining, graph |
| **Online Retail II** | [UCI](https://archive.ics.uci.edu/dataset/502/online+retail+ii) | CC BY 4.0 | 1,067,371 invoice lines of a UK online wholesaler 2009–2011 (GBP) | Real demand and price history for C2 and C3 |
| **M5 Forecasting** (Walmart) | [Kaggle](https://www.kaggle.com/competitions/m5-forecasting-accuracy) | Competition data, research/education use | Daily unit sales of 3,049 products in 10 stores 2011–2016 (USD), weekly prices, events and SNAP days | Demand history, price changes and calendar events for C2 and C3 |
| **BPI Challenge 2019** | [4TU.ResearchData](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1) | CC BY 4.0 | P2P event log: 251,734 purchase-order items, 1,595,923 events (2018) | Real P2P process mining for C1 |

Citations are in each adapter's `INFO` and in every `manifest.json`.

## Converting

Run from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m app.services.adapters olist
.\.venv\Scripts\python.exe -m app.services.adapters online_retail_ii --start 2011-06-01 --end 2011-12-01
.\.venv\Scripts\python.exe -m app.services.adapters m5 --store CA_1 --dept FOODS_3
.\.venv\Scripts\python.exe -m app.services.adapters bpi2019 --every 50
```

Common options:

- `--start` and `--end`: date window, with `--end` excluded.
- `--assumed-margin`: gross margin used to set unit cost.
- `--src` and `--out`: override the input and output folders.

Dataset-specific options:

- Olist: `--no-events`.
- M5: `--store`, `--dept` (or `ALL`), `--max-items`.
- BPI 2019: `--every`, `--max-cases`.

Each run writes:

- **Template CSVs.** Files are split into parts of at most 100,000 rows and 18 MB, which is under the upload limits
  of 200,000 rows and 20 MB.
- **`manifest.json`**, which records:
  - source files with size and MD5;
  - licence and citation;
  - the required organization currency and timezone;
  - options;
  - row statistics and every dropped source row, counted by reason;
  - the assumptions;
  - the upload order with SHA-256 of each output file.
- **`extras/`**: reference tables that are not templates (M5 calendar, BPI case attributes).

To load a dataset:

1. Create an organization with the currency and timezone named in the manifest.
2. Upload the files in the manifest's `upload_order`.

The currency is checked row by row. Loading a BRL file into an INR organization rejects every row; amounts are never
converted.

## Filling the gaps: real sales, reconstructed finance

The retail datasets (Online Retail II, M5) have real products, customers, orders and prices, but no suppliers,
purchase orders, receipts, stock counts, invoices, payments or cash. Without these, reconciliation, the planner and
the decision workflow have nothing to work on. `complete` reconstructs that missing side from the real sales, under
named assumptions, and keeps the two apart:

```powershell
.\.venv\Scripts\python.exe -m app.services.adapters complete online_retail_ii --start 2011-03-01 --end 2011-12-01 --top 40
.\.venv\Scripts\python.exe -m app.services.adapters complete m5 --start 2015-08-01 --end 2016-05-01 --top 40
```

It keeps the `--top` products by revenue in the window. The output goes to `data/converted/<dataset>_completed/`.

| Part | Files | Flag | Source |
|---|---|---|---|
| Real | products, customers, sales orders | `is_synthetic = false` | the source (unit cost: the assumed margin above) |
| Derived from real data | substitute and complement links on products | real file | substitute: same name family, closest price; complement: co-purchase lift ≥ 1.5 over ≥ 20 orders (not for M5, whose orders are whole store-days) |
| Reconstructed | suppliers, purchase orders, goods receipts, shipments, invoices, payments, stock and cash snapshots, event log | `is_synthetic = true` | the rules below |

**Reconstruction rules.** Every one is written into the manifest (`assumption_text`) with its parameters:

- **Suppliers.** Products are spread over 4 suppliers by revenue rank, with lead times of 7, 10, 14 and 21 days and
  payment terms of 30, 30, 45 and 60 days.
- **Purchasing.** Each product is reviewed every 7 days and ordered up to (lead + review + 7 days) × the trailing
  28-day mean of real demand, plus 1.65 × its daily standard deviation × √(lead + review). That is about 95 % cycle
  service.
- **Stockouts.** The real business shipped every real order. When the reconstructed stock would not cover one, an
  expedited same-day purchase is recorded and counted. This covers 10 % of units for Online Retail II, whose single
  wholesale orders reach 4,300 units, and 1.6 % for M5.
- **Shipments and invoices.**
  - Every real order line ships in full on the order day.
  - Customer invoices are raised at shipment. Account customers pay after 30 days; guest and walk-in customers pay on
    the day.
  - Supplier invoices are raised at receipt and paid on their due date.
- **Stock and cash.**
  - Opening stock is each product's order-up-to level.
  - Opening cash is 30 days of average purchase cost, raised if needed so that trade flows alone never fall below
    the reserve.
  - The reserve is 10 days of purchase cost.
  - Closing stock and cash are exact roll-forwards, so C1 reconciles them.
- **Not modelled:** operating expenses, wages, rent, tax, returns, damaged stock, short deliveries and discounts.

Because the reconstructed files are flagged synthetic, every reconciliation, plan, outcome and report built on them
keeps the synthetic flag. The demand, prices and customers in those results are real; the financial side is an
assumption. So that this is not mistaken for a wholly generated demo company, the app names the mix
(`app/services/datamix.py`): an organization whose committed real datasets are only products, customers and sales
orders, and whose finance-side datasets are synthetic, is labelled **"Real sales + rebuilt finance"** on its screens
(a hover text says what was rebuilt), each reconstructed dataset is marked **"Rebuilt (assumed)"**, and reports carry
the data label `REAL_SALES_REBUILT_FINANCE` instead of `SYNTHETIC`. Any other combination of real and synthetic data
is labelled "Mixed real and synthetic data" (`MIXED_REAL_AND_SYNTHETIC`); a fully generated organization still says
"Synthetic data" (`SYNTHETIC`).

### Loading into an organization

```powershell
.\.venv\Scripts\python.exe -m app.services.adapters load ..\data\converted\m5_completed --owner-email you@example.com --org-name "M5 Walmart CA_1 FOODS_3 (real sales, reconstructed finance)"
```

This creates the organization for an existing user, if that user has none of that name, with the manifest's
currency and timezone. It then uploads and commits every file through the normal ingestion pipeline, in upload order,
and runs C1 reconciliation.

**Verification (2026-12-04, local PostgreSQL).**

| Organization | Rows | Rejected | Reconciliation |
|---|---|---|---|
| Online Retail II, 2011-03-01 to 2011-12-01, top 40 products | 146,405 records; 34,228 real order lines from 3,168 real customers | 0 | ledger balanced; 0 errors, 0 warnings |
| M5 CA_1 FOODS_3, 2015-08-01 to 2016-05-01, top 40 products | 26,847 records; 9,845 real order lines | 0 | ledger balanced; 0 errors, 0 warnings |

On both, evidence readiness comes out CONDITIONAL and the planner finds a FEASIBLE plan.

The planner's default admin cost per purchase-order line now follows the organization's currency: INR 1,000, USD
12, GBP 10, EUR 10, BRL 60. Before this change it was 1,000 in every currency, which made ordering look far too
expensive in GBP or USD.

**ERP activity names.** C1 conformance recognises common SAP-style names for the reference steps, as used in BPI
2019: Create Purchase Order Item, Record Invoice Receipt, Clear Invoice, and the O2C equivalents. It also checks each
P2P case against its own matching policy when the event log gives one (see
[RECONCILIATION.md](RECONCILIATION.md#process-conformance-and-matching-policies)).

The real-data experiments that use all of this are E7–E10 in [EXPERIMENTS.md](EXPERIMENTS.md).

## Mapping rules

Values that are not in a source are not invented. When a template requires a missing field, the adapter fills it from
a named assumption, and the assumption is listed in the manifest. Today that applies to one field: **product unit
cost**.

**Unit cost (all retail datasets).** None of the retail datasets publishes costs. Unit cost is set to price ×
(1 − assumed gross margin): 30 % for Olist and Online Retail, 25 % for M5. Margins, COGS and inventory values computed
from it are therefore assumptions, not observations.

**Olist:**
- Customers use the stable `customer_unique_id`. The source issues a new `customer_id` per order.
- Each order item becomes a sales-order line, grouped by product: quantity is the item count, price is the mean item
  price.
- Freight charged to the customer becomes a line of the service SKU `FREIGHT`, with quantity equal to the freight in
  BRL, at a price of 1.00 and a cost of 1.00 (pass-through, no margin). This keeps invoice, shipped value and payments
  reconcilable.
- Shipment = hand-over to the carrier.
- Each order gets one AR invoice (items + freight), dated at payment approval and due the same day, because orders
  are prepaid.
- Payments are dated at approval, because the source has no settlement date.
- An O2C event log is built from the purchase, approval, carrier hand-over and delivery timestamps.
- Dropped: 625 cancelled orders, 609 unavailable orders, 8 orders without items and 6 zero-value payments.

**Online Retail II:**
- Each invoice is a sales order. Lines are grouped by stock code: quantities are summed, and price is the
  quantity-weighted mean.
- Lines without a customer id (234,245) go to one customer `GUEST`, so demand history stays complete.
- Dropped: 19,494 cancellations and returns, 4,884 non-merchandise codes (postage, fees, adjustments), 3,426
  non-positive quantities and 2,690 non-positive prices.
- No shipment, invoice or payment data exists in the source, so none is emitted.

**M5:**
- One store per organization.
- Each store-day becomes one aggregate sales order for the walk-in customer `STORE-<id>`. Each line carries that
  day's units at that week's price.
- Zero-sale days emit no line. Sales in weeks without a price are dropped and counted.
- Default scope: store CA_1, department FOODS_3, the last 365 days.

**BPI 2019:**
- The event log is kept as recorded, with the source's UTC offsets.
- The log is too large for one upload, so a deterministic sample is taken: every k-th case in file order (default 50,
  giving 5,035 cases and 30,693 events).
- Case attributes go to `extras/cases.csv`.
- Each event carries its item's matching policy (`matching_policy`), mapped from the item category:
  `3-way match, invoice after GR` → THREE_WAY_AFTER_GR, `3-way match, invoice before GR` → THREE_WAY_BEFORE_GR,
  `2-way match` → TWO_WAY, `Consignment` → CONSIGNMENT.

## Verification (2026-12-04)

Each adapter was run on the full downloaded source. Every output file was then parsed, mapped and validated with the
ingestion pipeline's own code, in upload order:

| Output | Rows | Rejected | Issues |
|---|---|---|---|
| Olist | 1,117,286 in 13 files (94,983 customers, 32,730 products, 199,814 order lines, 198,565 shipment lines, 98,199 invoices, 102,559 payments, 390,436 events) | 0 | none |
| Online Retail II | 1,002,470 in 12 files (5,853 customers, 4,707 products, 991,910 order lines) | 0 | none |
| M5 (CA_1, FOODS_3, 2015-05-23 to 2016-05-22) | 167,637 in 4 files (823 products, 166,813 order lines) | 0 | none |
| BPI 2019 (every 50th case) | 30,693 events, 33 activities | 0 | none |

The source counts read by the adapters match the publishers' figures:
- Olist: 99,441 orders.
- Online Retail II: 1,067,371 lines.
- BPI 2019: 251,734 cases and 1,595,923 events.

`tests/test_adapters.py` checks each mapping rule on small hand-built extracts and validates every emitted file. It
also commits a converted Olist extract through the API and runs C1 reconciliation:
- the ledger balances;
- freight-bearing orders reconcile;
- the only order-to-cash error is an order paid up front but never handed to a carrier.

The full Olist data has 617 orders that were never handed to a carrier. C1 should report each as a `billing_variance` error (billed but not shipped). The full Olist data has not yet been committed and reconciled end to end.

## Limitations

- Unit costs are assumed (see above). Gross margin on these datasets is a sensitivity input, not a finding.
- No dataset has stock counts, supplier master data or cash balances. Loaded as converted, C1 inventory and cash
  roll-forwards and C2 readiness show those items as missing, which is the correct outcome for these sources. The
  completed datasets fill them by reconstruction (above), labelled synthetic.
- Online Retail II and M5 contain no receivables, shipments or payments, so their C1 runs cover sales only.
- The BPI 2019 sample approximates, but does not equal, the variant frequencies of the full log.
- Olist (CC BY-NC-SA) and M5 restrict commercial use. This project is academic.
