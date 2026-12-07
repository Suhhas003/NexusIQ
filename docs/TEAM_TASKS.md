# NexusIQ task split

Five people, five contributions. Each person **owns** one part: they learn it well enough to demo and defend it,
write its chapter of the report, and make real improvements to it under their own name. Everyone also shares the
testing, report and presentation work at the end.

Replace "Teammate A-D" with names once the team agrees the split. Swapping parts is fine; the split below is a
starting point. Every task comes from a real open item in [PROGRESS.md](PROGRESS.md) or
[EXPERIMENTS.md](EXPERIMENTS.md), so none of it is make-work.

How to use this list:

* Do the **Learn** step first (about one week), then the **First task** (small, to get used to the workflow), then
  the **Main task**.
* Every code task ends in a pull request with tests, reviewed by one other person, and a short entry in
  `docs/PROGRESS.md` saying what changed and how it was tested.
* Tick tasks off here when merged, with the pull-request link.

---

## Suhas: C1 reconciliation, integration and releases

**Learn / hand over:** walk the team through the whole app once (setup, demo data, the five parts), and review
everyone's first pull request.

**First task**
- [ ] Add every teammate as a GitHub collaborator and to an organization on the live site.

**Main tasks**
- [ ] **Job recovery.** A server restart in the middle of a background job leaves it `running` forever. On startup,
      mark such jobs as failed with a clear message (or re-queue them), with a test.
- [ ] **Memory on the free server.** Measure the API's memory during reconciliation of the Online Retail II
      organization, and reduce it or document a safe size limit for uploads.
- [ ] **Dependency upgrades.** ECharts 6 (moderate security advisory) and, later, Next.js 16. Check every chart
      screen after the upgrade.

**Report chapter:** C1, system architecture, deployment.

---

## Teammate A: C2 evidence and value of information

**Learn:** [EVIDENCE.md](EVIDENCE.md), `backend/app/services/c2/`, `test_c2_*.py`, the **Evidence Readiness** screen
with the demo data, and experiment E1 in [EXPERIMENTS.md](EXPERIMENTS.md).

**First task**
- [ ] Add a test for one evidence case the current tests do not cover (for example: every item present but stale, or
      a deadline shorter than every acquisition time), and fix anything it reveals.

**Main task**
- [ ] **C2 on real data.** Experiments E7-E10 test C1, C3 and C4 on real data, but nothing tests C2 there. Design and
      run an experiment on the real-data organizations (for example, hide a share of the Online Retail II records
      and check whether C2 asks for the right missing items), label it as real data, and report the result even if
      it is negative.

**Also:** the **invitation flow**. Today a member must register before an Owner can add them. Add an invite by
email that creates a pending membership, with tests.

**Report chapter:** C2 and experiment E1 plus your new experiment.

---

## Teammate B: C3 causal spillover

**Learn:** [CAUSAL.md](CAUSAL.md), `backend/app/services/causal/`, `test_causal_recovery.py`,
`test_spillover_sign.py`, the **Intervention Workbench** screen, and experiments E3 and E9.

**First task**
- [ ] Make the Intervention Workbench explain each automatic check (placebo, overlap, group sizes) in plain words
      next to its pass/fail mark.

**Main task**
- [ ] **Reverse-causation warning.** E9 found that on Online Retail II, price cuts mostly reflect large orders getting
      wholesale prices, so the estimates are biased upward even though every check passes. Add a check that detects
      when "price cut" days coincide with unusually large orders (for example, the correlation between unit price and
      order quantity) and warns the analyst. Rerun E9 and report how many products it flags.

**Report chapter:** C3 and experiments E3 and E9.

---

## Teammate C: C4 liquidity-safe planner

**Learn:** [PLANNER.md](PLANNER.md), `backend/app/services/planner/`, the four planner test files, the
**Planner & Scenarios** screen, and experiments E4, E5 and E7.

**First task**
- [ ] On the planner screen, show for each alternative how close the lowest projected cash comes to the reserve
      (amount and day), so the risk is visible without opening the details.

**Main task**
- [ ] **Cash safety buffer.** E4 found that the deterministic plan breached the reserve in 8 of 28 feasible
      synthetic worlds, because it keeps cash close to the reserve and demand noise pushes it below. Add an optional
      buffer (a margin above the reserve, or a chance constraint from the forecast spread), expose it in the plan
      settings, and rerun E4 to measure the breach rate and the profit it costs.

**Also:** E7 found NexusIQ worse than the reorder-point rule on Online Retail II. Investigate why (forecast error of
41 %, order costs, lead times) and write up what you find.

**Report chapter:** C4 and experiments E4, E5 and E7.

---

## Teammate D: C5 decision provenance, reports and copilot

**Learn:** [ASSURANCE.md](ASSURANCE.md), `backend/app/services/decisions/`, `services/reports/`, `services/copilot/`,
the five C5 test files, the **Assurance Records**, **Approval & Execution**, **Outcome Evaluation** and **Reports
Centre** screens, and experiment E6.

**First task**
- [ ] Add a report or screen listing decisions waiting for approval longer than a set number of days, with a test.

**Main task**
- [ ] **Anchor the decision chains outside the database.** Today the chain anchors live in the same database as the
      trails, so someone who deletes the newest entry *and* moves the anchor back is not detected. Add a way to export
      a signed or timestamped anchor (for example a downloadable anchor file, or anchors included in the exported
      report) and a check that compares the database against it, with tests.

**Also:** login rate limiting and account lockout after repeated failed logins (currently missing), with tests.

**Report chapter:** C5, reports and copilot, and experiment E6.

---

## Everyone

- [ ] **Live-site testing week.** Each person uses the live site as a real user for one session per part (not only
      their own) and files bugs as GitHub issues with steps and screenshots.
- [ ] **Small user study.** 3-5 people outside the team try one decision end to end; note where they get stuck.
- [ ] **Report:** one chapter per part (above), plus introduction, related work, evaluation and conclusion shared out.
- [ ] **Presentation:** each owner presents and demos their own part.
- [ ] **Viva practice:** each person answers the five questions in [TEAM_GUIDE.md](TEAM_GUIDE.md#6-learning-your-part-for-the-viva)
      for their part in front of the others.
