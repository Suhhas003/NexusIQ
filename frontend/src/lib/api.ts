/**
 * Typed client for the NexusIQ FastAPI backend.
 * All numbers shown in the UI must come from these calls — the frontend never computes business truth.
 */

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

export type Role = "admin" | "owner" | "finance_manager" | "operations_manager" | "analyst";

export interface User {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
}

/** What an organization's committed data is made of (backend app.services.datamix). */
export interface DataMix {
  label: "empty" | "real" | "synthetic" | "real_sales_rebuilt_finance" | "mixed";
  text: string;
  detail: string | null;
  real_kinds: string[];
  synthetic_kinds: string[];
}

export interface OrgMembership {
  organization_id: string;
  organization_name: string;
  base_currency?: string;
  data_mix?: DataMix | null;
  role: Role;
  permissions: string[];
}

export interface Me {
  user: User;
  memberships: OrgMembership[];
}

export interface Organization {
  id: string;
  name: string;
  industry: string;
  base_currency: string;
  timezone: string;
  created_at: string;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  joined_at: string;
}

export interface AuditLog {
  id: string;
  actor_user_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  trace_id: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  database: { ok: boolean; dialect: string; error: string | null };
  time: string;
}

// ---------- Phase 2: Business Data Hub ----------

export interface FieldSpec {
  name: string;
  type: string;
  required: boolean;
  description: string;
  min: number | null;
  max: number | null;
  choices: string[];
}

export interface Template {
  kind: string;
  label: string;
  process: string;
  description: string;
  key: string[];
  references: { field: string; entity: string; entity_field: string }[];
  fields: FieldSpec[];
}

export type VersionStatus = "uploaded" | "validated" | "committing" | "committed" | "failed";

export interface DatasetVersion {
  id: string;
  dataset_id: string;
  version_no: number;
  status: VersionStatus;
  source_filename: string;
  file_sha256: string;
  file_size_bytes: number;
  source_columns: string[];
  mapping: Record<string, string>;
  row_count: number;
  accepted_rows: number;
  rejected_rows: number;
  warning_count: number;
  uploaded_by: string | null;
  created_at: string;
  validated_at: string | null;
  committed_at: string | null;
  error: string | null;
}

export interface Dataset {
  id: string;
  name: string;
  kind: string;
  description: string | null;
  is_synthetic: boolean;
  created_at: string;
  latest_version: DatasetVersion | null;
  version_count: number;
}

export interface DatasetDetail extends Dataset {
  versions: DatasetVersion[];
}

export interface RowIssue {
  field: string | null;
  code: string;
  severity: "error" | "warning";
  message: string;
}

export interface RawRow {
  row_number: number;
  status: "accepted" | "rejected" | "pending";
  data: Record<string, string | null>;
  normalized: Record<string, unknown> | null;
  errors: RowIssue[];
}

export interface FieldProfile {
  present: number;
  missing: number;
  missing_pct: number;
  distinct: number;
  min?: string | number | null;
  max?: string | number | null;
  sum?: string | null;
}

export interface Profile {
  fields?: Record<string, FieldProfile>;
  issue_counts?: Record<string, number>;
  freshness?: Record<string, unknown>;
  [k: string]: unknown;
}

export interface LineageStep {
  step: string;
  details: Record<string, unknown>;
  at: string;
}

export interface VersionDetail {
  version: DatasetVersion;
  dataset: Dataset;
  suggested_mapping: Record<string, string>;
  mapping_problems: string[];
  profile: Profile;
  lineage: LineageStep[];
  preview: RawRow[];
}

export interface Issue {
  id: string;
  row_number: number | null;
  field: string | null;
  code: string;
  severity: "error" | "warning";
  message: string;
}

export interface Job {
  id: string;
  kind: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  params: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface UploadInput {
  file: File | Blob;
  filename: string;
  kind: string;
  datasetId?: string;
  datasetName?: string;
  description?: string;
}

const qs = (params: Record<string, string | number | undefined>) => {
  const e = Object.entries(params).filter(([, v]) => v !== undefined && v !== "");
  return e.length ? "?" + e.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join("&") : "";
};

// ---------- Phase 3: C1 reconciled business state ----------

export type Severity = "error" | "warning" | "info";

export interface CheckResult {
  status: "pass" | "warn" | "fail";
  errors: number;
  warnings: number;
  info: number;
  codes: Record<string, number>;
}

export interface Kpis {
  revenue: string;
  cogs: string;
  purchase_price_variance: string;
  gross_profit: string;
  gross_margin_pct: string | null;
  cash: string;
  receivables: string;
  inventory_value: string;
  payables: string;
  grni: string;
  working_capital: string;
  definitions: Record<string, string>;
}

export interface WeekRow {
  week: number;
  start: string;
  revenue: string;
  cogs: string;
  cash_in: string;
  cash_out: string;
  closing_cash: string;
}

export interface TrialBalanceRow {
  account: string;
  name: string;
  type: string;
  debit: string;
  credit: string;
  balance: string;
}

export interface TrialBalance {
  accounts: TrialBalanceRow[];
  total_debit: string;
  total_credit: string;
  balanced: boolean;
  as_of?: string | null;
  is_synthetic?: boolean;
}

export interface Stats {
  count: number;
  mean: number | null;
  median: number | null;
  p90: number | null;
  min: number | null;
  max: number | null;
}

export interface RunSummary {
  record_count: number;
  journal_entries: number;
  postings: number;
  trial_balance: TrialBalance;
  kpis: Kpis;
  weekly: WeekRow[];
  inventory_rollforward: Record<string, string | boolean | null>[];
  cash_rollforward: Record<string, string | boolean>[];
  cash_daily: { date: string; in: string; out: string; closing: string }[];
  purchase_orders: Record<string, string>[];
  order_to_cash: Record<string, string | number>;
  aging: Record<"AR" | "AP", { open_count: number; buckets: Record<string, string> }>;
  suppliers: SupplierPerf[];
  customers: CustomerPerf[];
  checks: Record<string, CheckResult>;
  exceptions: Record<Severity, number>;
}

export interface SupplierPerf {
  supplier: string;
  name: string;
  purchase_orders: number;
  received_orders: number;
  declared_lead_time_days: number | null;
  declared_payment_terms_days: number | null;
  declared_capacity_per_week: string | null;
  observed_lead_time_days: Stats;
  on_time_pct: number | null;
  partial_delivery_pct: number | null;
}

export interface CustomerPerf {
  customer: string;
  name: string;
  segment: string | null;
  terms_days: number | null;
  invoiced: string;
  paid_invoices: number;
  days_to_pay: Stats;
  days_late: Stats;
  paid_late_pct: number | null;
}

export interface Run {
  id: string;
  status: "running" | "succeeded" | "failed";
  created_at: string;
  finished_at: string | null;
  data_fingerprint: string;
  is_synthetic: boolean;
  period_start: string | null;
  period_end: string | null;
  error: string | null;
  stale: boolean;
  source_version_count: number;
  exceptions: Partial<Record<Severity, number>>;
}

export interface RunDetail extends Run {
  summary: RunSummary;
  assumptions: string[];
}

export interface ReconException {
  id: string;
  check: string;
  code: string;
  severity: Severity;
  object_type: string;
  object_key: string;
  message: string;
  amount: string | null;
  quantity: string | null;
  details: Record<string, unknown>;
}

export interface JournalEntry {
  entry_no: number;
  entry_date: string;
  source_type: string;
  source_key: string;
  rule: string;
  description: string;
  is_synthetic: boolean;
  postings: { line_no: number; account: string; debit: string; credit: string; sku: string | null;
    quantity: string | null; counterparty: string | null }[];
}

export interface ProcessInfo {
  cases: number;
  events: number;
  reference_model: string[] | null;
  completed_cases: number;
  activities: Record<string, number>;
  case_duration_days: Stats;
  conformance: {
    cases_with_violations: number;
    /** P2P only: cases per matching policy ("REFERENCE" = no policy recorded, checked against the reference model). */
    policies?: Record<string, number>;
    violations: { earlier: string; later: string; policy?: string | null; cases: number }[];
  };
  engine?: string;
  variants?: { activities: string[]; cases: number }[];
  dfg?: { from: string; to: string; count: number; mean_hours: number | null }[];
  discovery_error?: string;
}

export interface ProcessOverview {
  run_id: string;
  computed_at: string | null;
  stale: boolean;
  is_synthetic: boolean;
  process: { event_count: number; processes: Record<string, ProcessInfo> };
  suppliers: SupplierPerf[];
  customers: CustomerPerf[];
  purchase_orders: Record<string, string>[];
  order_to_cash: Record<string, string | number>;
}

export interface CaseDetail {
  case_id: string;
  process: string | null;
  events: { event_id: string; activity: string; timestamp: string; resource: string | null; object_type: string | null;
    object_id: string | null }[];
  records: Record<string, Record<string, unknown>[]>;
  journal_entries: { entry_no: number; date: string; rule: string; source_type: string; source_key: string;
    description: string; postings: { account: string; debit: string; credit: string }[] }[];
}

export interface OverviewKpis {
  available: boolean;
  reason?: string;
  run_id?: string;
  computed_at?: string | null;
  stale?: boolean;
  is_synthetic?: boolean;
  period_start?: string | null;
  period_end?: string | null;
  kpis?: Kpis;
  weekly?: WeekRow[];
  checks?: Record<string, CheckResult>;
  exceptions?: Record<Severity, number>;
  aging?: RunSummary["aging"];
  ledger_balanced?: boolean;
  purchase_match?: { total: number; matched: number; in_progress: number; mismatched: number; matched_pct: number | null };
  trend?: { week: number; previous_week: number; revenue_pct: number | null; gross_profit_pct: number | null;
    closing_cash_pct: number | null } | null;
}

// ---- C2: decision evidence readiness and value of information ----

export type Readiness = "READY" | "CONDITIONAL" | "INSUFFICIENT";
export type RecommendedAction = "PROCEED" | "REQUEST_INFORMATION" | "CONSERVATIVE_ALTERNATIVES" | "ABSTAIN";

export interface EvidenceSource { kind: "declared" | "derived" | "submitted" | "computed"; detail: string;
  dataset_version_id: string | null; rows: number[] }

export interface EvidenceItem {
  key: string; label: string; hard: boolean; dimension: string; status: "PASS" | "WARN" | "FAIL"; message: string;
  value: unknown; display: string | null; age_days: number | null; basis: string | null; sources: EvidenceSource[];
  acquirable: boolean; acquisition: { cost: number; days: number; action: string } | null;
}

export interface VoiRow {
  key: string; label: string; basis: string; voi: number; cost: number; net_voi: number; days: number | null;
  action: string | null; decision_varies: boolean; order_range: [number, number];
  prior: { min: number; median: number; max: number };
}

export interface PlanAlternative {
  name: string; order_qty: number; order_value: number; expected_utility: number; p10_utility: number;
  stockout_prob: number; expected_units_short: number; cash_breach_prob: number; expected_end_stock: number;
}

export interface VoiModel {
  model_ran: boolean; reason?: string; model_version?: string;
  parameters?: { horizon_days: number; samples: number; seed: number; grid: number[] };
  inputs?: Record<string, unknown> & { price: number; purchase_cost: number; margin: number; mean_daily_demand: number;
    cash_reserve: number };
  expected_utility_now?: number; voi?: VoiRow[]; joint_voi?: { voi: number; cost: number } | null;
  alternatives?: PlanAlternative[]; assumptions: string[];
}

export interface InfoRequest { key: string; label: string; action: string; cost: number; days: number;
  voi: number | null; net_voi: number | null; required: boolean }

export interface EvidenceContent {
  decision_type: string; scope: { sku: string }; as_of: string; is_synthetic: boolean; data_fingerprint: string;
  reconciliation_run_id: string | null; readiness_status: Readiness; recommended_action: RecommendedAction;
  reasons: string[]; requests: InfoRequest[]; items: EvidenceItem[];
  metrics: { items: number; passed: number; warnings: number; failed: number; hard_failed: number;
    completeness_pct: number; by_dimension: Record<string, { pass: number; warn: number; fail: number }>;
    provenance: Record<string, number> };
  model: VoiModel | null;
  parameters: { voi_threshold: number; deadline_days: number; horizon_days: number; samples: number; seed: number };
  engine_version: string; label: "SYNTHETIC" | "OBSERVED_DATA"; estimate_kind: string | null;
}

export interface DecisionType {
  key: string; label: string; description: string; scope: string[]; voi: boolean;
  requirements: { key: string; label: string; hard: boolean; dimension: string; acquirable: boolean; cost: number;
    days: number; action: string }[];
  submittable: Record<string, { item: string; label: string; min: number; max: number }>;
}

export interface EvidenceSnapshot { id: string; seq: number; readiness_status: Readiness;
  recommended_action: RecommendedAction; data_fingerprint: string; reconciliation_run_id: string | null;
  model_version: string; content_hash: string; created_at: string; content: EvidenceContent }

export interface DecisionRequest {
  id: string; decision_type: string; scope: { sku: string }; question: string | null; as_of: string;
  parameters: Record<string, number>; created_at: string; evaluations: number; readiness_status: Readiness | null;
  recommended_action: RecommendedAction | null; is_synthetic: boolean | null; stale: boolean;
}

export interface DecisionRequestDetail extends DecisionRequest {
  snapshots: EvidenceSnapshot[];
  submissions: { id: string; item_key: string; value: number; note: string | null; created_at: string }[];
}

// ---- C3: causal, spillover-aware intervention estimates ----

export type C3Label = "CAUSAL_ESTIMATE" | "PREDICTIVE_ESTIMATE" | "INSUFFICIENT_DATA";
export type C3Role = "target" | "substitute" | "complement";

export interface Refutation { test: string; original?: number; new_effect?: number; p_value?: number | null;
  passed: boolean | null; meaning: string; error?: string }

export interface C3Estimate {
  role: C3Role; sku: string | null; estimator: "naive" | "backdoor" | "dml"; ate: number | null;
  ci_low: number | null; ci_high: number | null; baseline: number | null; true_ate: number | null; n: number;
  n_treated: number; refutations: Refutation[]; note: string | null;
  error?: number | null; abs_pct_error?: number | null; covers_truth?: boolean | null; method?: string;
}

export interface C3ImpactLine { role: C3Role; sku: string; baseline_per_day: number; effect_per_day: number;
  effect_pct: number | null; units_over_promotion: number; extra_units: number; on_hand: number | null;
  stock_sufficient: boolean | null; margin_change: { p05: number; p50: number; p95: number } }

export interface C3Result {
  source: "org_data" | "synthetic_benchmark"; label: C3Label; is_synthetic: boolean; engine_version: string;
  roles?: Partial<Record<C3Role, string>>; adjustment_set: string[]; dag: string[][]; assumptions: string[];
  estimates: C3Estimate[]; reasons?: string[]; notes?: string[];
  checks?: { check: string; passed: boolean; detail: string }[];
  panel?: { days: number; promoted_days: number; other_days: number; first_day: string | null;
    last_day: string | null; dropped_days: number; reference_price: number | null; promo_price: number | null;
    discount_depth: number | null; series: ({ day: string; promo: number } & Partial<Record<C3Role, number>>)[] };
  impact?: { days: number; discount: number; lines: C3ImpactLine[];
    net_margin_change: { p05: number; p50: number; p95: number; prob_positive: number }; method: string;
    estimator_used: Partial<Record<C3Role, string>> } | null;
  design_reference?: { effect_pct: Partial<Record<C3Role, number>>; caveat: string } | null;
  parameters?: Record<string, unknown>;
  scm?: { stores: number; weeks: number; seed: number; confounding: number; promoted_share: number;
    effects: Record<C3Role, number> };
  truth?: Record<C3Role, { ate_units: number; ate_pct: number; att_units: number; design_effect_pct: number }>;
  mean_abs_pct_error?: Record<string, number>;
  seconds?: number;
}

export interface Intervention {
  id: string; kind: string; source: "org_data" | "synthetic_benchmark"; target_sku: string | null;
  substitute_sku: string | null; complement_sku: string | null; params: Record<string, unknown>;
  status: "queued" | "running" | "succeeded" | "failed"; label: C3Label | null; is_synthetic: boolean;
  content_hash: string | null; error: string | null; created_at: string; finished_at: string | null; stale: boolean;
}

export interface InterventionDetail extends Intervention {
  result: C3Result | null; estimates: C3Estimate[]; job_id: string | null;
}

export interface C3Candidates {
  threshold: number; default_adjustment: string[]; adjustments: Record<string, string>;
  items: { sku: string; name: string | null; sales_days: number; price_cut_days: number;
    substitute_sku: string | null; complement_sku: string | null }[];
}

// ---- C4: liquidity-constrained planner and stress tests ----

export interface C4Check { constraint: string; passed: boolean; detail: string; days?: number[] }

export interface C4Metrics {
  revenue: number; purchase_spend: number; order_lines: number; holding_cost: number; ordering_cost: number;
  end_stock_value: number; contribution: number; shortage_penalty: number; objective: number; lowest_cash: number;
  lowest_cash_day: number; end_cash: number; terminal_liquidity: number; cash_floor: number; breach_days: number;
  fill_rate: number; lost_units: number; lost_sales_value: number;
}

export interface C4Action {
  seq: number; day: number | null; date: string | null;
  action: "place_purchase_order" | "pay_supplier" | "accept_shortfall" | "no_order";
  sku: string; name: string; supplier: string; qty: number; amount: number; rationale: string;
  arrival_day?: number; arrival_date?: string; payment_day?: number; payment_date?: string;
}

export interface C4Explanation {
  reasons: { constraint: string; inherent: boolean | null; message: string; sku?: string;
    largest_payables?: { date: string; amount: number }[] }[];
  suggestions: string[];
}

export interface C4Alternative {
  key: string; description: string; kind: "optimised" | "least_violation" | "baseline";
  settings: Record<string, number | null>; feasible: boolean; recommended: boolean; fallback: boolean;
  checks: C4Check[]; metrics: C4Metrics; fill_by_sku: Record<string, number>;
  solver: { status: string; elastic_status?: string; seconds: number; gap: number | null; objective?: number } | null;
  explanation: C4Explanation | null; orders: { sku: string; day: number; qty: number }[]; actions: C4Action[];
  series: { cash: number[]; cash_floor: number; inventory: Record<string, number[]> };
}

export interface C4Product {
  sku: string; name: string; supplier: string; lead_days: number; terms_days: number; unit_cost: number;
  price: number; promo_price: number; on_hand: number; demand_per_day: number; days_of_cover: number | null;
  on_order: number; sources: Record<string, string>;
}

export interface C4Inputs {
  start: string; end: string; horizon_days: number; cash: number; min_cash: number; collect_lag_days: number;
  known_flows_in: number; known_flows_out: number; products: C4Product[];
  suppliers: { code: string; capacity_week: number | null; sources: Record<string, string> }[];
  sources: Record<string, unknown> & { intervention?: { id: string; label: string; days: number; discount: number;
    applied: string[]; content_hash: string } };
  assumptions?: string[]; warnings?: string[]; excluded?: { sku: string; reason: string }[]; is_synthetic?: boolean;
}

export interface C4Result {
  engine_version: string; status: "FEASIBLE" | "INFEASIBLE"; recommended: string | null; fallback: string | null;
  explanation: C4Explanation | null; alternatives: C4Alternative[]; inputs: C4Inputs;
  settings: Record<string, number | null>; assumptions: string[]; warnings: string[];
  excluded: { sku: string; reason: string }[]; demand_basis: "PREDICTIVE" | "CAUSAL"; is_synthetic: boolean;
  label: string; label_note: string; seconds?: number;
}

export interface C4Arm {
  profit_mean: number; profit_p05: number; profit_worst: number; lowest_cash_p05: number; lowest_cash_worst: number;
  breach_days_mean: number; runs_with_breach: number; runs_with_terminal_breach: number;
  terminal_liquidity_worst: number; fill_rate_mean: number; fill_rate_worst: number; lost_units_mean: number;
  replans_mean: number; runs_replanned: number; replan_success: number | null; cash_p05: number[]; cash_p50: number[];
  example_replans: { day: number; trigger: string; failed_checks: string[]; new_plan_feasible: boolean;
    new_orders: number }[];
  example_events: { day: number; event: string }[];
}

export interface C4StressResult {
  engine_version: string; alternative: string; runs: number; seed: number; replan: boolean; label: "SIMULATED";
  cash_floor: number; method: string; worst_case: { scenario: string; profit_p05: number };
  scenarios: { scenario: string; name: string; runs: number; params: Record<string, unknown>; as_planned: C4Arm;
    replanned: C4Arm | null }[];
}

export interface C4ScenarioRun {
  id: string; alternative_key: string; params: Record<string, unknown>; status: Job["status"];
  result: C4StressResult | null; content_hash: string | null; error: string | null; seconds: number | null;
  created_at: string; finished_at: string | null;
}

export interface C4Plan {
  id: string; params: Record<string, unknown>; status: Job["status"]; outcome: "FEASIBLE" | "INFEASIBLE" | null;
  recommended: string | null; fallback: string | null; intervention_id: string | null; is_synthetic: boolean;
  content_hash: string | null; error: string | null; created_at: string; finished_at: string | null; stale: boolean;
}

export interface C4PlanDetail extends C4Plan { result: C4Result | null; scenario_runs: C4ScenarioRun[];
  job_id: string | null }

export interface C4Options { scenarios: { key: string; name: string }[]; default_scenarios: string[];
  alternatives: Record<string, string> }

export interface C4OptimizeBody {
  horizon_days?: number; skus?: string[] | null; demand_uplift?: number; min_cash?: number | null;
  cash_buffer?: number; service_level?: number; budget?: number | null; order_cost?: number; holding_rate?: number;
  shortage_penalty?: number; cover_days?: number; intervention_id?: string | null;
}

export interface GraphNode {
  id: string;
  type: string;
  key: string;
  label?: string;
  missing?: boolean;
  depth?: number;
  [k: string]: unknown;
}

export interface GraphSummary {
  nodes: number;
  edges: number;
  node_types: Record<string, number>;
  edge_types: Record<string, number>;
  missing_nodes: string[];
}

export interface Neighborhood {
  center: string;
  depth: number;
  truncated: boolean;
  nodes: GraphNode[];
  edges: { source: string; target: string; type: string; relation?: string }[];
}

export interface Impact {
  start: GraphNode;
  max_depth: number;
  reached: number;
  by_type: Record<string, { count: number; examples: string[] }>;
  affected_products: string[];
  exposure: { open_payables: string; open_receivables: string };
  paths: Record<string, string[]>;
}

// ---------- Phase 7: C5 decision assurance, reports, copilot ----------

export interface C5Gate { gate: string; severity: "hard" | "warning"; passed: boolean; detail: string }
export interface C5GateSummary { can_approve: boolean; blocking: string[]; warnings: string[]; needs_acknowledgement: boolean }

export interface C5Approval {
  id: string; seq: number; action: "submitted" | "approved" | "rejected" | "modified" | "closed";
  actor_user_id: string | null; actor_role: string | null; actor_name: string | null; comment: string | null;
  gates: C5Gate[]; record_hash: string; prev_hash: string | null; entry_hash: string; created_at: string;
}

export type C5EventType = "order_placed" | "order_received" | "payment_made" | "action_skipped" | "note";

export interface C5Execution {
  id: string; seq: number; event_type: C5EventType; action_seq: number | null; sku: string | null; event_date: string;
  quantity: number | null; amount: number | null; note: string | null; actor_user_id: string | null;
  deviation: { planned_date?: string; days_late?: number | null; planned_qty?: number; qty_diff?: number;
    planned_amount?: number; amount_diff?: number; skipped?: boolean };
  prev_hash: string | null; entry_hash: string; created_at: string;
}

export interface C5ExecStatus { seq: number; sku: string; status: "skipped" | "placed" | "assumed_as_planned" | "received";
  day?: number; qty?: number; delivery_delay?: number | null; delivered_share?: number | null }

export interface C5OutcomeMetrics { profit: number; fill_rate: number; lowest_cash: number; end_cash: number;
  breach_days: number; lost_units: number }
export interface C5Interval { mean: number; low: number | null; high: number | null; n: number }
export interface C5Waterfall { metric: "cash" | "units_sold"; day: number; date: string; predicted: number;
  execution_effect: number; demand_effect: number; unexplained: number; observed: number }

export interface C5OutcomeResult {
  kind: "SIMULATED" | "OBSERVED"; label: string; verdict: string; caveat: string; engine_version: string;
  execution: C5ExecStatus[]; events_recorded: number; seconds?: number;
  // simulated
  scenario?: { key: string; name: string }; runs?: number; seed?: number; predicted?: C5OutcomeMetrics;
  realised?: C5OutcomeMetrics; baseline?: C5OutcomeMetrics; vs_prediction?: C5OutcomeMetrics;
  vs_baseline?: Record<keyof C5OutcomeMetrics, C5Interval>; runs_with_breach?: number; cash_p50?: number[];
  baseline_cash_p50?: number[]; predicted_cash?: number[]; cash_floor?: number; baseline_policy?: string;
  method?: string;
  // observed
  window?: { start: string; horizon_days: number }; coverage?: number; message?: string; observed_days?: number;
  observed_through?: string; waterfalls?: C5Waterfall[];
  per_sku?: { sku: string; name: string; forecast_demand: number; observed: boolean; observed_sales: number | null; forecast_error: number | null;
    predicted_sold: number; replayed_sold: number; stock_date: string | null; predicted_stock: number | null;
    observed_stock: number | null }[];
  cash_observed?: { day: number; date: string; amount: number }[]; replayed_cash?: number[];
  matched_baseline?: { label: string; policy: string; decision: { units_sold: number; end_cash: number; lowest_cash: number };
    baseline: { units_sold: number; end_cash: number; lowest_cash: number } };
  notes?: string[];
}

export interface C5Outcome {
  id: string; kind: "SIMULATED" | "OBSERVED"; params: Record<string, unknown>; status: Job["status"];
  verdict: string | null; result: C5OutcomeResult | null; content_hash: string | null; error: string | null;
  created_at: string; finished_at: string | null;
}

export interface C5Artifact { kind: string; id: string; content_hash: string; engine_version: string | null; created_at: string }

export interface C5Record {
  schema: string;
  decision: { number: number; revision: number; parent_id: string | null; type: string; title: string;
    rationale: string | null; created_by: { user_id: string; name: string }; created_at: string };
  data: { fingerprint: string | null; fingerprint_at_decision: string; plan_data_current: boolean; is_synthetic: boolean;
    plan_start: string; plan_end: string; horizon_days: number; currency: string };
  artifacts: C5Artifact[];
  evidence: { sku: string; request_id: string; snapshot_id: string; seq: number; readiness_status: string;
    recommended_action: string; reasons: string[]; not_passed: { key: string; label: string; status: string; hard: boolean }[];
    data_fingerprint: string; same_data_as_plan: boolean }[];
  causal: { intervention_id: string; label: string; target_sku: string; substitute_sku: string | null;
    complement_sku: string | null } | null;
  plan: { plan_id: string; alternative: string; description: string; kind: string; modified: boolean;
    modifications: { sku: string; day: number; before: number; after: number }[]; settings: Record<string, number | null>;
    feasible: boolean; checks: C4Check[]; metrics: C4Metrics; actions: C4Action[];
    orders: { sku: string; day: number; qty: number }[];
    series: { cash: number[]; cash_floor: number; inventory: Record<string, number[]> };
    recommended_by_planner: string | null; fallback_by_planner: string | null; planner_outcome: string;
    alternatives_considered: { key: string; kind: string; feasible: boolean; contribution: number; fill_rate: number;
      lowest_cash: number; purchase_spend: number }[] };
  stress: { scenario_run_id: string; alternative: string; runs: number; seed: number; label: string;
    scenarios: { scenario: string; name: string; fill_rate: number; profit_mean: number; profit_p05: number;
      lowest_cash_worst: number; runs_with_breach: number; replanned_fill_rate: number | null;
      replanned_runs_with_breach: number | null }[];
    worst_case: { scenario: string; profit_p05: number } } | null;
  labels: Record<string, string | null>;
  assumptions: string[]; warnings: string[]; excluded: { sku: string; reason: string }[]; caveats: string[];
}

export type C5Status = "pending_approval" | "approved" | "rejected" | "superseded" | "executing" | "closed";

export interface C5Decision {
  id: string; number: number; revision: number; parent_id: string | null; ref: string; decision_type: string;
  title: string; status: C5Status; plan_id: string; alternative_key: string; scenario_run_id: string | null;
  intervention_id: string | null; is_synthetic: boolean; record_hash: string; created_by: string | null;
  created_at: string; decided_at: string | null; closed_at: string | null; stale: boolean;
  purchase_spend: number | null; order_lines: number | null; feasible: boolean | null;
}

export interface C5DecisionDetail extends C5Decision {
  rationale: string | null; record: C5Record; approvals: C5Approval[]; execution_events: C5Execution[];
  outcomes: C5Outcome[]; children: string[]; gates: C5Gate[] | null; gate_summary: C5GateSummary | null;
  can_approve: boolean; executed: { status: C5ExecStatus[]; events_recorded: number } | null;
}

export interface C5Verification {
  intact: boolean; record_hash: string; data_current: boolean; data_note: string; verified_at: string;
  checks: { check: string; passed: boolean; detail: string }[];
  artifacts: { kind: string; id: string; cited_hash: string; recomputed_hash?: string; passed: boolean; detail: string }[];
}

export interface C5Assurance { id: string; ref: string; status: C5Status; record: C5Record; record_hash: string;
  verification: C5Verification }

export interface ReportSpec { key: string; title: string; description: string; formats: ("csv" | "json" | "html")[];
  needs_decision: boolean; allowed: boolean }

export interface CopilotAnswer {
  question: string; intent: string; answer: string; refused: boolean; guard: string | null; tool: string | null;
  args: Record<string, unknown>; facts: ({ label: string; value: string | number } & Record<string, unknown>)[];
  citations: ({ kind: string; id: string } & Record<string, string>)[]; labels: string[]; suggestions: string[];
  llm_used: false; note: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
    public traceId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface Session {
  token: string | null;
  orgId: string | null;
}

type Fetch = typeof fetch;

export function createClient(getSession: () => Session, fetchImpl: Fetch = (...a) => fetch(...a)) {
  async function request<T>(method: string, path: string, body?: unknown, orgScoped = true, raw = false): Promise<T> {
    const { token, orgId } = getSession();
    const isForm = typeof FormData !== "undefined" && body instanceof FormData;
    const headers: Record<string, string> = { Accept: raw ? "*/*" : "application/json" };
    if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (orgScoped && orgId) headers["X-Org-Id"] = orgId;

    let res: Response;
    try {
      res = await fetchImpl(`${API_BASE}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "network_error", `Cannot reach the NexusIQ API at ${API_BASE}. Is the backend running?`);
    }
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    if (raw && res.ok) return text as T;
    let data: unknown = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!res.ok) {
      const err = (data as { error?: { code?: string; message?: string; details?: unknown; trace_id?: string } })?.error;
      throw new ApiError(
        res.status,
        err?.code ?? "http_error",
        err?.message ?? `Request failed (${res.status})`,
        err?.details,
        err?.trace_id,
      );
    }
    return data as T;
  }

  return {
    health: () => request<Health>("GET", "/health", undefined, false),
    register: (email: string, full_name: string, password: string) =>
      request<User>("POST", "/api/v1/auth/register", { email, full_name, password }, false),
    login: (email: string, password: string) =>
      request<{ access_token: string; expires_in: number }>("POST", "/api/v1/auth/login", { email, password }, false),
    me: () => request<Me>("GET", "/api/v1/auth/me", undefined, false),
    createOrganization: (body: { name: string; base_currency?: string; timezone?: string; industry?: string }) =>
      request<Organization>("POST", "/api/v1/organizations", body, false),
    getOrganization: (id: string) => request<Organization>("GET", `/api/v1/organizations/${id}`),
    updateOrganization: (id: string, body: Partial<Omit<Organization, "id" | "created_at">>) =>
      request<Organization>("PATCH", `/api/v1/organizations/${id}`, body),
    listMembers: (orgId: string) => request<Member[]>("GET", `/api/v1/organizations/${orgId}/members`),
    addMember: (orgId: string, email: string, role: Role) =>
      request<Member>("POST", `/api/v1/organizations/${orgId}/members`, { email, role }),
    changeRole: (orgId: string, userId: string, role: Role) =>
      request<Member>("PATCH", `/api/v1/organizations/${orgId}/members/${userId}`, { role }),
    removeMember: (orgId: string, userId: string) =>
      request<void>("DELETE", `/api/v1/organizations/${orgId}/members/${userId}`),
    auditLogs: (limit = 50, offset = 0) =>
      request<Page<AuditLog>>("GET", `/api/v1/audit-logs?limit=${limit}&offset=${offset}`),

    // Business Data Hub
    templates: () => request<Template[]>("GET", "/api/v1/datasets/templates"),
    templateCsv: (kind: string) =>
      request<string>("GET", `/api/v1/datasets/templates/${encodeURIComponent(kind)}.csv`, undefined, true, true),
    upload: (u: UploadInput) => {
      const f = new FormData();
      f.append("file", u.file, u.filename);
      f.append("kind", u.kind);
      if (u.datasetId) f.append("dataset_id", u.datasetId);
      if (u.datasetName) f.append("dataset_name", u.datasetName);
      if (u.description) f.append("description", u.description);
      return request<VersionDetail>("POST", "/api/v1/datasets/upload", f);
    },
    datasets: (limit = 50, offset = 0) => request<Page<Dataset>>("GET", `/api/v1/datasets${qs({ limit, offset })}`),
    dataset: (id: string) => request<DatasetDetail>("GET", `/api/v1/datasets/${id}`),
    version: (id: string) => request<VersionDetail>("GET", `/api/v1/datasets/versions/${id}`),
    setMapping: (id: string, mapping: Record<string, string>) =>
      request<VersionDetail>("PUT", `/api/v1/datasets/versions/${id}/mapping`, { mapping }),
    versionRows: (id: string, p: { status?: string; limit?: number; offset?: number } = {}) =>
      request<Page<RawRow>>("GET", `/api/v1/datasets/versions/${id}/rows${qs(p)}`),
    versionIssues: (id: string, p: { severity?: string; code?: string; limit?: number; offset?: number } = {}) =>
      request<Page<Issue>>("GET", `/api/v1/datasets/versions/${id}/issues${qs(p)}`),
    commitVersion: (id: string) => request<Job>("POST", `/api/v1/datasets/versions/${id}/commit`),
    job: (id: string) => request<Job>("GET", `/api/v1/jobs/${id}`),
    loadDemo: (seed?: number) => request<Job>("POST", `/api/v1/demo/abc-retail${qs({ seed })}`),
    entityCounts: () => request<Record<string, number>>("GET", "/api/v1/entities"),
    resetDemo: () => request<{ removed: Record<string, number> }>("POST", "/api/v1/demo/abc-retail/reset"),

    // C1: reconciliation, ledger, processes, graph
    startReconciliation: () => request<Job>("POST", "/api/v1/reconciliation/runs"),
    runs: (limit = 20, offset = 0) => request<Page<Run>>("GET", `/api/v1/reconciliation/runs${qs({ limit, offset })}`),
    latestRun: () => request<RunDetail>("GET", "/api/v1/reconciliation/runs/latest"),
    run: (id: string) => request<RunDetail>("GET", `/api/v1/reconciliation/runs/${id}`),
    runExceptions: (id: string, p: { check?: string; severity?: string; code?: string; limit?: number; offset?: number } = {}) =>
      request<Page<ReconException>>("GET", `/api/v1/reconciliation/runs/${id}/exceptions${qs(p)}`),
    trialBalance: (asOf?: string) => request<TrialBalance>("GET", `/api/v1/ledger/trial-balance${qs({ as_of: asOf })}`),
    journal: (p: { account?: string; source_type?: string; source_key?: string; limit?: number; offset?: number } = {}) =>
      request<Page<JournalEntry>>("GET", `/api/v1/ledger/entries${qs(p)}`),
    overviewKpis: () => request<OverviewKpis>("GET", "/api/v1/overview/kpis"),
    processOverview: () => request<ProcessOverview>("GET", "/api/v1/processes/overview"),
    processCase: (caseId: string) => request<CaseDetail>("GET", `/api/v1/processes/cases/${encodeURIComponent(caseId)}`),
    graphSummary: () => request<GraphSummary>("GET", "/api/v1/graph/summary"),
    graphSearch: (q: string) => request<GraphNode[]>("GET", `/api/v1/graph/nodes${qs({ q })}`),
    graphNeighborhood: (node: string, depth = 1, limit = 120) =>
      request<Neighborhood>("GET", `/api/v1/graph/neighborhood${qs({ node, depth, limit })}`),
    graphImpact: (node: string, depth = 4) => request<Impact>("GET", `/api/v1/graph/impact${qs({ node, depth })}`),

    // C3: intervention workbench
    interventionCandidates: (threshold = 0.05) =>
      request<C3Candidates>("GET", `/api/v1/interventions/candidates${qs({ threshold })}`),
    estimateIntervention: (body: { target_sku: string; substitute_sku?: string | null; complement_sku?: string | null;
      price_cut_threshold?: number; adjustment?: string[]; assumptions_confirmed?: boolean; promotion_days?: number }) =>
      request<Job>("POST", "/api/v1/interventions/estimate", body),
    runBenchmark: (body: { stores?: number; weeks?: number; seed?: number; confounding?: number }) =>
      request<Job>("POST", "/api/v1/interventions/benchmark", body),
    interventions: (limit = 30, offset = 0) =>
      request<Page<Intervention>>("GET", `/api/v1/interventions${qs({ limit, offset })}`),
    intervention: (id: string) => request<InterventionDetail>("GET", `/api/v1/interventions/${id}`),
    // C4: planner and scenario simulator
    planOptions: () => request<C4Options>("GET", "/api/v1/plans/options"),
    planInputs: (p: { horizon_days?: number; demand_uplift?: number; min_cash?: number | null } = {}) =>
      request<C4Inputs>("GET", `/api/v1/plans/inputs${qs({ ...p, min_cash: p.min_cash ?? undefined })}`),
    optimizePlan: (body: C4OptimizeBody) => request<Job>("POST", "/api/v1/plans/optimize", body),
    simulatePlan: (id: string, body: { alternative?: string | null; scenarios?: string[]; runs?: number; seed?: number;
      replan?: boolean }) => request<Job>("POST", `/api/v1/plans/${id}/simulate`, body),
    plans: (limit = 30, offset = 0) => request<Page<C4Plan>>("GET", `/api/v1/plans${qs({ limit, offset })}`),
    plan: (id: string) => request<C4PlanDetail>("GET", `/api/v1/plans/${id}`),
    // C2: decision evidence readiness and VOI
    decisionTypes: () => request<DecisionType[]>("GET", "/api/v1/decision-readiness/types"),
    readiness: (type: string, sku: string, asOf?: string) =>
      request<EvidenceContent>("GET", `/api/v1/decision-readiness/${encodeURIComponent(type)}${qs({ sku, as_of: asOf })}`),
    decisionRequests: (limit = 50, offset = 0) =>
      request<Page<DecisionRequest>>("GET", `/api/v1/decision-requests${qs({ limit, offset })}`),
    decisionRequest: (id: string) => request<DecisionRequestDetail>("GET", `/api/v1/decision-requests/${id}`),
    createDecisionRequest: (body: { decision_type: string; sku: string; question?: string; as_of?: string;
      parameters?: Partial<EvidenceContent["parameters"]> }) =>
      request<DecisionRequestDetail>("POST", "/api/v1/decision-requests", body),
    reevaluateDecision: (id: string) => request<DecisionRequestDetail>("POST", `/api/v1/decision-requests/${id}/evaluate`),
    submitEvidence: (id: string, body: { item_key: string; value: number; note?: string }) =>
      request<DecisionRequestDetail>("POST", `/api/v1/decision-requests/${id}/submissions`, body),

    // C5: decision assurance records, approvals, execution, outcomes
    decisions: (status?: string, limit = 50, offset = 0) =>
      request<Page<C5Decision>>("GET", `/api/v1/decisions${qs({ status, limit, offset })}`),
    decision: (id: string) => request<C5DecisionDetail>("GET", `/api/v1/decisions/${id}`),
    createDecision: (body: { plan_id: string; alternative?: string | null; scenario_run_id?: string | null;
      title?: string; rationale?: string }) => request<C5DecisionDetail>("POST", "/api/v1/decisions", body),
    assurance: (id: string) => request<C5Assurance>("GET", `/api/v1/decisions/${id}/assurance`),
    approveDecision: (id: string, body: { comment?: string; acknowledge_warnings?: boolean }) =>
      request<C5DecisionDetail>("POST", `/api/v1/decisions/${id}/approve`, body),
    rejectDecision: (id: string, comment: string) =>
      request<C5DecisionDetail>("POST", `/api/v1/decisions/${id}/reject`, { comment }),
    modifyDecision: (id: string, body: { orders: { sku: string; day: number; qty: number }[]; comment: string }) =>
      request<C5DecisionDetail>("POST", `/api/v1/decisions/${id}/modify`, body),
    recordExecution: (id: string, body: { event_type: C5EventType; action_seq?: number | null; event_date: string;
      quantity?: number | null; amount?: number | null; note?: string | null }) =>
      request<C5Execution>("POST", `/api/v1/decisions/${id}/execution`, body),
    closeDecision: (id: string, comment: string) =>
      request<C5DecisionDetail>("POST", `/api/v1/decisions/${id}/close`, { comment }),
    evaluateOutcome: (id: string, body: { kind: "SIMULATED" | "OBSERVED"; scenario?: string; runs?: number; seed?: number }) =>
      request<Job>("POST", `/api/v1/decisions/${id}/outcomes`, body),
    // Reports Centre and copilot
    reports: () => request<ReportSpec[]>("GET", "/api/v1/reports"),
    exportReport: (key: string, format: "csv" | "json" | "html", decisionId?: string) =>
      request<string>("GET", `/api/v1/reports/${encodeURIComponent(key)}${qs({ format, decision_id: decisionId })}`,
        undefined, true, true),
    copilotTools: () => request<{ intents: string[]; examples: string[]; max_length: number; guards: string[] }>(
      "GET", "/api/v1/copilot/tools"),
    askCopilot: (question: string) => request<CopilotAnswer>("POST", "/api/v1/copilot/ask", { question }),

    entityRows: (entity: string, limit = 50, offset = 0) =>
      request<Page<Record<string, unknown>>>("GET", `/api/v1/entities/${encodeURIComponent(entity)}${qs({ limit, offset })}`),
  };
}

export type ApiClient = ReturnType<typeof createClient>;

/** Human-readable error text for any thrown value. */
export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "validation_error" && Array.isArray(e.details)) {
      return (e.details as { loc: string[]; msg: string }[])
        .map((d) => `${d.loc.filter((l) => l !== "body").join(".")}: ${d.msg}`)
        .join("; ");
    }
    return e.message;
  }
  return e instanceof Error ? e.message : "Unexpected error";
}
