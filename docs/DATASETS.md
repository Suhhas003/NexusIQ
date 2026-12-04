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
- No dataset has stock counts, supplier master data or cash balances, so C1 inventory and cash roll-forwards and C2
  readiness show those items as missing. That is the correct outcome for these sources. The synthetic company covers
  them.
- Online Retail II and M5 contain no receivables, shipments or payments, so their C1 runs cover sales only.
- The BPI 2019 sample approximates, but does not equal, the variant frequencies of the full log.
- Olist (CC BY-NC-SA) and M5 restrict commercial use. This project is academic.
