# NexusIQ from zero: a beginner's guide

This guide assumes you know nothing about the project, about business accounting, or about the libraries it uses.
Read it in order. Each section builds on the one before. When you finish, read [TEAM_GUIDE.md](TEAM_GUIDE.md) to set
up the code, and [TEAM_TASKS.md](TEAM_TASKS.md) to see your part.

Contents:

1. [The business story](#1-the-business-story)
2. [The problem NexusIQ solves](#2-the-problem-nexusiq-solves)
3. [C1: do the records agree?](#3-c1-do-the-records-agree)
4. [C2: do we know enough to decide?](#4-c2-do-we-know-enough-to-decide)
5. [C3: what does a price cut really do?](#5-c3-what-does-a-price-cut-really-do)
6. [C4: what should we buy, without running out of cash?](#6-c4-what-should-we-buy-without-running-out-of-cash)
7. [C5: who decided what, and did it work?](#7-c5-who-decided-what-and-did-it-work)
8. [How we prove it works: experiments](#8-how-we-prove-it-works-experiments)
9. [The software words you will hear](#9-the-software-words-you-will-hear)
10. [A four-week learning plan](#10-a-four-week-learning-plan)
11. [Glossary](#11-glossary)

---

## 1. The business story

Imagine a small shop, **ABC Retail**. It does two things all day: it **buys** goods from suppliers and **sells**
them to customers. (The demo data in the app is exactly such a company, made up.)

### Buying: "purchase to pay" (P2P)

1. **Purchase order (PO).** ABC Retail tells a supplier: "send us 100 bags at ₹60 each."
2. **Goods receipt (GR).** The bags arrive; someone counts them and records "received 100 bags."
3. **Supplier invoice.** The supplier sends a bill: "you owe us ₹6,000, due in 30 days."
4. **Payment.** ABC Retail pays the ₹6,000.

The 30 days are the **payment terms**. The days between ordering and the goods arriving are the **lead time**.

### Selling: "order to cash" (O2C)

1. **Sales order.** A customer orders 10 bags at ₹100 each.
2. **Shipment (fulfilment).** ABC Retail sends the bags.
3. **Sales invoice.** ABC Retail bills the customer ₹1,000.
4. **Customer payment.** The customer pays.

### Stock and cash

* **Stock (inventory):** what is on the shelf. It goes up with receipts and down with shipments.
* **Cash:** money in the bank. It goes up with customer payments and down with supplier payments.
* **Minimum cash reserve:** the amount the owner never wants to fall below, for example ₹50,000 for rent and salaries.

The tension in every shop: buy too little and you run out of stock and lose sales; buy too much, or at the wrong
time, and you run out of cash.

### Bookkeeping in one idea: double entry

Accountants record every event twice, as a **debit** in one account and a **credit** in another, so the two sides
always balance. Example: when 100 bags arrive, *Inventory* goes up by ₹6,000 and *Goods received, not yet invoiced*
goes up by ₹6,000. When the invoice comes, that second amount moves to *Accounts payable* (money we owe). When we pay,
*Accounts payable* goes down and *Cash* goes down.

The list of all these entries is the **ledger**. If the debits and credits do not add up, something is wrong. You do
not need to be an accountant for this project; you only need the idea that **every event leaves a balanced trace, so
mistakes show up.**

---

## 2. The problem NexusIQ solves

In a real company:

* The records live in different places (spreadsheets, the warehouse system, the accounts package) and often
  **disagree**: an invoice for goods that never arrived, a stock count that does not match the records, a payment
  for an unknown invoice.
* Decisions ("order 500 more units", "cut the price by 10 %") are made on **gut feeling**, with missing data nobody
  noticed.
* A price cut looks like a success because sales went up, but sales might have gone up anyway, and a similar
  product may have **lost** the sales.
* A purchase plan that looks profitable can **run the bank account dry** because suppliers must be paid before
  customers pay.
* Afterwards, nobody can show **who approved what, based on which data**, or whether it actually worked.

Ordinary dashboards ("business intelligence") show charts, but they do not check the data, do not say what is
missing, do not separate cause from coincidence, and do not keep a trustworthy record.

NexusIQ is a **pipeline** for one decision, with five steps. Each step is one contribution:

```
records ──> C1 check they agree ──> C2 enough evidence? ──> C3 effect of a price cut ──> C4 cash-safe plan ──> C5 approve, record, evaluate
```

---

## 3. C1: do the records agree?

**Everyday version:** checking your bank statement against your receipts, and your cupboard against your shopping
list.

C1 takes every uploaded record and does three things.

**a) Writes the ledger.** Every receipt, invoice, shipment and payment becomes a balanced journal entry, using fixed
rules (the table in [RECONCILIATION.md](RECONCILIATION.md)). The same data always gives the same ledger.

**b) Runs checks**, and reports what it finds. It never fixes anything by itself. Examples:

| Check | Plain meaning | Example finding |
|---|---|---|
| Stock roll-forward | Opening stock + received − shipped should equal the next stock count | "Counted 40 bags, records say 45" |
| Cash roll-forward | Opening cash + money in − money out should equal the bank balance | "Cash went below the reserve on 12 March" |
| Three-way match | PO, goods receipt and supplier invoice should agree | "Invoiced ₹6,500 for goods worth ₹6,000" |
| Order to cash | Every billed order should have been shipped | "Customer billed, goods never sent" |
| Process order | Steps should happen in the right order | "Invoice paid before the goods arrived" |

**c) Rebuilds the process.** From the timestamps of the steps it draws the actual flow (which steps follow which, how
long they take, the common paths). This is called **process mining**; the library is **PM4Py**. It also builds a
**dependency graph** (supplier → product → customer → cash) with **NetworkX**.

**Where to see it:** **Process & Finance** (tabs Reconciliation, Ledger, Stock & cash, Processes) and
**Dependency Graph**.

**Real-data result:** on the real BPI 2019 purchasing log of a large company, C1 found all 11 real policy violations
(experiment E8). On three months of real Olist orders, it found all 88 orders that were billed but never shipped
(E10).

---

## 4. C2: do we know enough to decide?

**Everyday version:** a doctor deciding whether to order one more blood test before treating. The test costs money
and time. It is worth it only if the result could change the treatment.

Before planning a purchase, C2 makes a **checklist** of every fact the decision needs: recent sales, current stock,
the supplier's lead time, cash, and so on. Each item gets **PASS**, **WARN** or **FAIL**, and says where the value
came from (master data, computed from records, typed in by a user, or produced by C1).

Then:

* **Value of information (VOI):** for each uncertain item, C2 simulates the decision many times (Monte Carlo) with
  and without knowing it, and asks "how much better is the decision on average if we know this first?" If that
  gain is bigger than the cost of finding out, the item is worth getting.
* **Recommendation:** one of four answers.

| Answer | When |
|---|---|
| **Proceed** | Everything needed is there |
| **Request information** | Something is missing and worth getting before the deadline |
| **Conservative alternatives** | Some doubt remains but finding out is not worth it; choose a cautious option |
| **Abstain** | Something essential cannot be obtained in time; do not decide yet |

Every evaluation is saved with a fingerprint (a hash), so later you can prove what was known at the time.

**Where to see it:** **Evidence Readiness**.

**Result:** in synthetic tests with missing data (E1), poor decisions fell from 81 out of 300 without C2 to 22 out
of 300 with it, while spending far less on information than checking everything.

---

## 5. C3: what does a price cut really do?

**Everyday version:** ice-cream sales and sunburn both rise in summer. Ice cream does not cause sunburn; the sun
causes both. Mixing these up is confusing **correlation** with **causation**.

The shop cuts the price of a product (the **target**) and sales go up. Was it the price cut? Maybe not:

* Shops often run promotions in busy weeks or busy seasons, when sales would have been higher anyway. These hidden
  common causes are **confounders**.
* A similar product (the **substitute**, like Pepsi for Coke) may lose sales, so the shop gains less than it seems.
* A product bought together (the **complement**, like chips with dip) may gain sales.

C3 estimates the effect on all three, while **adjusting** for confounders (weekday, trend, store traffic):

* **Naive comparison:** promoted days minus normal days. Simple and usually biased; shown only for comparison.
* **Backdoor adjustment** with **DoWhy**, and **double machine learning** with **EconML**: statistical methods that
  remove the part of the difference explained by the confounders.
* **Checks:** a placebo test (shuffle which days count as promoted; a real effect should disappear), overlap (are promoted and
  normal days comparable?) and group sizes.
* **Label:** the result is called **causal** only if every check passes *and* a person confirms the assumptions;
  otherwise it is called **predictive**. NexusIQ never sells a guess as a cause.

Because nobody knows the true effect in real data, C3 is also tested on **made-up data with known true effects**
(target +45 %, substitute −25 %, complement +30 %) to see which method recovers the truth.

**Where to see it:** **Intervention Workbench**.

**Results:** on synthetic data, the full C3 picked the right promotion decision in 35 of 36 cases, against 9 for the
naive method (E3). On real Online Retail II data, the checks passed but the estimates were inflated, because there
low prices mostly mean big wholesale orders, not promotions (E9). That is an honest negative result and the reason
a human must confirm the assumptions.

---

## 6. C4: what should we buy, without running out of cash?

**Everyday version:** planning a month of groceries on a fixed budget, knowing some shops deliver late and your
salary arrives on the 30th.

C4 builds a day-by-day **purchase plan** for the next few weeks (default 42 days): how much of each product to order,
on which day. The plan must:

* keep cash **above the reserve on every day**, counting when suppliers must be paid and when customers pay;
* respect **lead times** (an order placed today arrives later), supplier **capacity** and **payment terms**;
* meet a **service level** (sell most of the demand);
* make as much profit as possible within those rules.

Finding the best plan among millions of possibilities is an **optimisation** problem. C4 uses **OR-Tools CP-SAT**, a
solver from Google: you describe the rules and the goal, and it searches for the best plan. If no plan can satisfy
every rule, C4 says which rule makes it impossible instead of quietly breaking it.

It offers three alternatives: **balanced**, **cash-conservative** (keeps 20 % extra reserve) and **service-first**
(aims for 99 % of demand), and compares them with a
simple **reorder-point rule** ("when stock falls below X, order Y"), which is what many shops do.

Then it **stress-tests** the plan with **SimPy**, a simulation library: what if a delivery is late or short, a
customer pays late, or demand jumps? When a disruption breaks the plan, it **replans** from the new situation.

**Where to see it:** **Planner & Scenarios**.

**Results:** honest and mixed. On synthetic worlds, C4's plans breached the cash reserve less badly than plans that
ignore cash, but the deterministic plan still breached it in 8 of 28 feasible worlds when demand was noisy (E4). On
real Online Retail II demand, it did worse than the simple reorder-point rule (E7). These are open problems in
[TEAM_TASKS.md](TEAM_TASKS.md).

---

## 7. C5: who decided what, and did it work?

**Everyday version:** a sealed envelope with the decision, the facts it was based on, and the signatures of who
approved it, plus a diary that cannot be secretly edited.

A chosen C4 plan becomes a **decision** with a **Decision Assurance Record (DAR)**. The DAR holds the plan, the C2
evidence, the stress-test results, the data fingerprint and the caveats, all at the moment of the decision.

* **Approval gates:** the decision needs approvals before it can run. Examples: **four eyes** (the person who asks
  cannot be the only one who approves), evidence must be good enough, data must be recent, the stress test must be
  acceptable.
* **Tamper evidence with hashes:** a **hash** (SHA-256) is a fingerprint of some data; change one character and the
  fingerprint changes completely. The DAR has a hash. Approvals and execution steps form a **hash chain**: each entry
  includes the previous entry's fingerprint, like a notebook where every page quotes the page before. Change or
  delete an old page and the chain no longer matches. NexusIQ re-checks the chain on demand.
* **Execution tracking:** what was actually ordered, received and paid.
* **Outcome evaluation:** afterwards, did the decision do better than doing nothing (a **matched baseline**)? Both a
  simulated and an observed comparison are possible.
* **Reports Centre:** exports (HTML, CSV, JSON) of decisions, inventory, reconciliation findings, the trial balance
  and the audit trail.
* **Copilot:** answers questions such as "what is my cash position?" by reading stored results only. It does not use
  a language model, so it cannot make numbers up.

**Where to see it:** **Assurance Records**, **Approval & Execution**, **Outcome Evaluation**, **Reports Centre**,
**AI Executive Copilot**.

**Results (E6):** the outcome evaluation's 20-run interval contained the true difference in 139 of 150 cases. All
100 attempts to edit a record, a cited artifact or a trail entry were detected, and so were all 20 deletions of the
newest trail entry.

---

## 8. How we prove it works: experiments

A research project must show that its ideas beat simpler approaches. NexusIQ is compared with five **baselines**:

| Baseline | What it is |
|---|---|
| B0 | Plain dashboards: show numbers, recommend nothing |
| B1 | Predictive analytics: forecast demand and order up to a level, with no cash view |
| B2 | The reorder-point rule, ignoring cash and capacity |
| B3 | The same optimiser as C4, but without the ledger's scheduled payments and receipts |
| B4 | The optimiser on process data with no cash limits |

There are ten experiments:

* **E1-E6 (Part A)** run on **synthetic** (made-up) worlds where the true answer is known, so accuracy can be
  measured.
* **E7-E10 (Part B)** run on **real public data**: Online Retail II (a UK wholesaler), M5 (a Walmart store), BPI
  Challenge 2019 (a company's purchasing log) and Olist (Brazilian online orders). Real data has no answer key, so
  these test behaviour on real patterns.

Some of the real datasets only contain sales. Their purchasing, stock and cash side was **rebuilt** from the sales
under stated assumptions, and the app labels them **"Real sales + rebuilt finance."** The project never presents
made-up or assumed data as real, and it reports negative results.

Everything is in [EXPERIMENTS.md](EXPERIMENTS.md). Rerun it with `python -m research.run_all` (see
[TEAM_GUIDE.md](TEAM_GUIDE.md)).

---

## 9. The software words you will hear

| Word | Meaning here |
|---|---|
| **Frontend** | The website you click on. Built with **Next.js** (a React framework) in **TypeScript**. Folder `frontend/`. |
| **Backend / API** | The program that does the work and answers the website's requests. Built with **FastAPI** in **Python**. Folder `backend/`. |
| **Endpoint** | One address the API answers, for example `GET /api/v1/plans`. All are listed at `/docs`. |
| **Database** | Where data is stored: **PostgreSQL** (live) or **SQLite** (your laptop). |
| **Migration** | A script that changes the database's tables, in `backend/alembic/versions/`. |
| **Job** | Slow work (uploads, reconciliation, planning) done in the background while the page waits. |
| **Test** | Code that checks other code, run with `pytest` (backend) or `npm test` (frontend). |
| **Git, commit** | Version control; a commit is a saved, described change. |
| **Branch** | Your own copy of the code to work on without touching `main`. |
| **Pull request (PR)** | A request to merge your branch into `main`, where others review it. |
| **CI** | GitHub automatically runs all tests on every pull request. |
| **Deploy** | Putting the code on the live site: **Vercel** (website), **Render** (API), **Neon** (database). Merging to `main` deploys automatically. |

---

## 10. A four-week learning plan

**Week 1: the app as a user**
- Read sections 1-2 of this guide.
- Register on the live site (https://nexus-iq-rouge.vercel.app), create your own organization, and load the ABC
  Retail demo from **Business Data Hub**.
- Click every page in the left menu. For each, write one sentence: "this page shows ___."

**Week 2: the five parts**
- Read sections 3-8.
- On the demo, follow one decision end to end: **Process & Finance** (run reconciliation) → **Evidence Readiness**
  (evaluate a product) → **Intervention Workbench** (analyse a price cut) → **Planner & Scenarios** (build a plan,
  run a stress test) → create a decision → approve it in **Approval & Execution** → **Outcome Evaluation**.
- Explain that flow to another teammate in five minutes.

**Week 3: your part in depth**
- Set up the code on your laptop ([TEAM_GUIDE.md](TEAM_GUIDE.md), section 3).
- Read your part's design doc and its tests.
- Run your part's tests, then change one number in a test and watch it fail. Undo it.
- Add a `print` in your part's main service function, use the matching screen, and see your print in the backend
  terminal.

**Week 4: your first contribution**
- Do the **First task** for your part in [TEAM_TASKS.md](TEAM_TASKS.md): branch, change, test, pull request.
- Prepare answers to the five viva questions in [TEAM_GUIDE.md](TEAM_GUIDE.md#6-learning-your-part-for-the-viva).

Useful free background, if you want more depth:
- Double-entry bookkeeping: any "accounting basics" introduction (debits, credits, trial balance).
- Process mining: the PM4Py documentation's getting-started page.
- Causal inference: "correlation vs causation" and "confounding" introductions; then the DoWhy documentation.
- Optimisation: the OR-Tools CP-SAT getting-started guide.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| Abstain | C2's answer when an essential fact cannot be obtained in time: do not decide yet |
| Baseline | A simpler method NexusIQ is compared against (B0-B4) |
| Causal / predictive | Causal: an effect that passed every check and whose assumptions a person confirmed. Predictive: an estimate without that guarantee |
| Complement | A product bought together with the target (chips and dip) |
| Confounder | A hidden factor that affects both the treatment and the result (summer, for ice cream and sunburn) |
| CP-SAT | Google OR-Tools solver C4 uses to find the best plan |
| DAR | Decision Assurance Record: the sealed record of one decision |
| Double entry | Recording every event as a balanced debit and credit |
| Double machine learning | A method that uses machine learning to remove confounders' influence before estimating an effect |
| Four eyes | Rule that a decision needs a second person's approval |
| Fulfilment | Shipping an order to a customer |
| Goods receipt (GR) | Recording that ordered goods arrived |
| Hash / hash chain | A fingerprint of data; a chain where each entry includes the previous fingerprint, so edits show |
| Lead time | Days from ordering to goods arriving |
| Ledger | The list of all balanced accounting entries |
| Monte Carlo | Running a simulation many times with random inputs to see the range of outcomes |
| O2C | Order to cash: sales order, shipment, invoice, customer payment |
| P2P | Purchase to pay: purchase order, goods receipt, supplier invoice, payment |
| Payment terms | Days allowed before an invoice must be paid |
| Placebo test | Shuffle the treatment; a real effect should vanish |
| Process mining | Rebuilding the real order of business steps from timestamps |
| Reconciliation | Checking that records that should agree do agree |
| Reorder-point rule | "When stock falls below X, order Y", the common simple method |
| Reserve (minimum cash) | Cash the business must never fall below |
| Roll-forward | Opening amount + movements in − movements out = expected closing amount |
| Service level | Share of customer demand the plan must meet |
| Substitute | A product customers switch to (Pepsi for Coke) |
| Synthetic data | Made-up data with known answers, always labelled |
| Three-way match | PO, goods receipt and supplier invoice must agree |
| Value of information (VOI) | How much better a decision gets, on average, by learning a fact first |
