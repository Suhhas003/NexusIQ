/**
 * The 15 primary screens from the master instruction (§8), grouped so the decision-orchestration
 * pipeline — not the dashboard — leads the navigation. `phase` is the milestone in which the screen
 * gets a working backend; until then the screen states plainly that it is not implemented.
 */

export interface NavItem {
  slug: string; // "" = /app
  label: string;
  short?: string; // sidebar label when the full one is too long
  group: "Decision pipeline" | "Business state" | "Support";
  phase: number;
  contribution?: string;
  summary: string;
}

export const NAV: NavItem[] = [
  { slug: "", label: "Executive Overview", short: "Overview", group: "Decision pipeline", phase: 1,
    summary: "Workspace status, pipeline progress and, from Phase 3, reconciled KPIs." },
  { slug: "evidence", label: "Decision Evidence Readiness", short: "Evidence Readiness", group: "Decision pipeline", phase: 4, contribution: "C2",
    summary: "Decision-specific gates, freshness, lineage, value of information and proceed / request / alternatives / abstain." },
  { slug: "interventions", label: "Intervention Workbench", group: "Decision pipeline", phase: 5, contribution: "C3",
    summary: "Treatment, outcome, confounders, assumptions and causal / spillover estimates with uncertainty." },
  { slug: "planner", label: "Planner & Scenario Simulator", short: "Planner & Scenarios", group: "Decision pipeline", phase: 6, contribution: "C4",
    summary: "CP-SAT action sequences under cash, stock, supplier and service constraints; SimPy stress tests and replanning." },
  { slug: "decisions", label: "Decision Assurance Records", short: "Assurance Records", group: "Decision pipeline", phase: 7, contribution: "C5",
    summary: "Persistent record of evidence, estimates, plan, approvals, execution and outcome." },
  { slug: "approvals", label: "Approval & Execution", group: "Decision pipeline", phase: 7, contribution: "C5",
    summary: "Approve, reject or modify plans; record execution events and deviations." },
  { slug: "outcomes", label: "Outcome Evaluation", group: "Decision pipeline", phase: 7, contribution: "C5",
    summary: "Predicted vs simulated vs observed outcomes against a defined baseline." },
  { slug: "data-hub", label: "Business Data Hub", group: "Business state", phase: 2,
    summary: "CSV/XLSX upload, schema mapping, preview, validation and event-log import." },
  { slug: "datasets", label: "Dataset Catalogue", group: "Business state", phase: 2,
    summary: "Versioned datasets, row-level validation reports and lineage." },
  { slug: "explorer", label: "Process & Finance Explorer", short: "Process & Finance", group: "Business state", phase: 3, contribution: "C1",
    summary: "P2P/O2C cases, linked journal postings, inventory and cash roll-forwards, reconciliation exceptions." },
  { slug: "graph", label: "Dependency Graph", group: "Business state", phase: 3, contribution: "C1",
    summary: "Typed business-object graph and downstream impact tracing." },
  { slug: "reports", label: "Reports Centre", group: "Support", phase: 7,
    summary: "Executive, finance, inventory, process and decision reports for export." },
  { slug: "copilot", label: "AI Executive Copilot", group: "Support", phase: 7,
    summary: "Guarded natural-language questions routed to read-only typed backend tools." },
  { slug: "settings", label: "Settings", group: "Support", phase: 1,
    summary: "Organization profile, members and roles, audit trail and system health." },
];

export const navBySlug = (slug: string) => NAV.find((n) => n.slug === slug);
