"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Activity, AlertTriangle, Eye, FlaskConical, Hash, Play, Scale } from "lucide-react";
import { Accent } from "@/components/brand";
import { CHART, EChart } from "@/components/chart";
import { SyntheticBadge, Table, Td } from "@/components/data";
import {
  DecisionList, EmptyState, NavLinks, StatusPill, fmtDay, money, pct, signed, useIdParam,
} from "@/components/decisions";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton } from "@/components/ui";
import { errorMessage, type C5DecisionDetail, type C5Outcome, type C5OutcomeResult, type C5Waterfall, type Job } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";

const SCENARIOS: [string, string][] = [
  ["base", "No disruption (demand noise only)"], ["supplier_delay", "Every delivery 7 days late"],
  ["partial_delivery", "Suppliers deliver 60 % of each order"], ["late_collection", "Customers pay 14 days late"],
  ["demand_surge", "Demand 30 % above forecast"], ["demand_drop", "Demand 30 % below forecast"],
  ["combined", "Late deliveries, late customers, demand +15 %"], ["random_mix", "Random mix of disruptions"],
];
const VERDICT: Record<string, { label: string; tone: "green" | "amber" | "red" | "slate" }> = {
  MET_PREDICTION: { label: "Met the prediction", tone: "green" },
  BELOW_PREDICTION: { label: "Below the prediction", tone: "amber" },
  CASH_RESERVE_BREACHED: { label: "Cash reserve breached", tone: "red" },
  NO_OBSERVATIONS: { label: "No observations yet", tone: "slate" },
  PARTIAL_WINDOW: { label: "Part of the period observed", tone: "amber" },
  FULL_WINDOW: { label: "Whole period observed", tone: "green" },
};

export default function OutcomesPage() {
  const { api, can } = useAuth();
  const [id, setId] = useIdParam("/app/outcomes");
  const [d, setD] = useState<C5DecisionDetail | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (x: string, pick?: string) => {
    setError(null);
    try {
      const det = await api.decision(x);
      setD(det);
      const done = det.outcomes.filter((o) => o.status === "succeeded");
      setSel(pick ?? done[done.length - 1]?.id ?? null);
    } catch (e) { setError(errorMessage(e)); }
  }, [api]);
  useEffect(() => { setD(null); if (id) load(id); }, [id, load]);

  async function evaluate(body: { kind: "SIMULATED" | "OBSERVED"; scenario?: string; runs?: number }) {
    if (!d) return;
    setError(null);
    try {
      const done = await waitForJob(api.job, await api.evaluateOutcome(d.id, body), setJob);
      if (done.status === "failed") setError(`Evaluation failed: ${done.error}`);
      await load(d.id, (done.result as { outcome_id?: string } | null)?.outcome_id);
    } catch (e) { setError(errorMessage(e)); }
  }
  const running = job !== null && (job.status === "queued" || job.status === "running");
  const o = d?.outcomes.find((x) => x.id === sel) ?? null;
  const evaluable = d && ["approved", "executing", "closed"].includes(d.status);

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C5</Badge>{d && <SyntheticBadge synthetic={d.is_synthetic} />}</>}
        title={<>Outcome <Accent>evaluation</Accent></>}
        subtitle="What the decision predicted against a simulated or observed realisation, the parts that can be attributed, and a baseline policy on the same conditions."
      />
      {error && <Alert>{error}</Alert>}
      <div className="grid gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
        <DecisionList title="Approved decisions" statuses="approved,executing,closed" selectedId={id} onOpen={setId}
          empty="No approved decision yet." />
        <div className="min-w-0 space-y-6">
          {!id ? (
            <EmptyState icon={Scale} title="Select an approved decision">
              A <b>simulated</b> evaluation replays the orders as executed, next to the reorder-point rule on the same random draws.
              An <b>observed</b> evaluation uses sales, cash and stock imported for the plan period after the plan was made.
            </EmptyState>
          ) : !d ? <Skeleton className="h-80" /> : (
            <>
              <Card>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm font-semibold">{d.ref}</span><StatusPill status={d.status} />
                  <span className="text-sm text-slate-600">{d.title}</span>
                </div>
                <p className="mt-1 text-sm text-slate-600">{d.executed?.events_recorded ?? 0} execution event(s) recorded.
                  Orders without events are replayed as planned.</p>
                <div className="mt-2"><NavLinks id={d.id} /></div>
              </Card>
              {!evaluable ? <Alert kind="info">Outcomes are evaluated once the decision is approved.</Alert>
                : can("decision:create") && <RunCard running={running} job={job} onRun={evaluate} />}
              {d.outcomes.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {d.outcomes.map((x) => (
                    <button key={x.id} onClick={() => setSel(x.id)}
                      className={`rounded-xl border px-3 py-1.5 text-left text-xs ${x.id === sel ? "border-brand-300 bg-brand-50" : "border-line bg-white hover:bg-slate-50"}`}>
                      <b>{x.kind.toLowerCase()}</b> · {x.status === "succeeded" ? VERDICT[x.verdict ?? ""]?.label ?? x.verdict : x.status}
                      <span className="block text-slate-500">{fmtDay(x.created_at)}</span>
                    </button>
                  ))}
                </div>
              )}
              {o && <OutcomeView o={o} />}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function RunCard({ running, job, onRun }: { running: boolean; job: Job | null;
  onRun: (b: { kind: "SIMULATED" | "OBSERVED"; scenario?: string; runs?: number }) => void }) {
  const [scenario, setScenario] = useState("base");
  const [runs, setRuns] = useState("20");
  return (
    <Card title="Evaluate" icon={Play}>
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_110px_auto]">
        <Select id="oc-scn" label="Simulated scenario" value={scenario} onChange={(e) => setScenario(e.target.value)}>
          {SCENARIOS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
        </Select>
        <Field id="oc-runs" label="Runs" type="number" min={2} max={100} value={runs} onChange={(e) => setRuns(e.target.value)} />
        <div className="flex items-end">
          <Button disabled={running} onClick={() => onRun({ kind: "SIMULATED", scenario, runs: Number(runs) })}>
            <FlaskConical className="h-4 w-4" aria-hidden /> Simulate
          </Button>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-line pt-3">
        <Button variant="secondary" disabled={running} onClick={() => onRun({ kind: "OBSERVED" })}>
          <Eye className="h-4 w-4" aria-hidden /> Compare with observed data
        </Button>
        <span className="text-xs text-slate-500">Uses sales, cash and stock for the plan period imported after the plan was made.</span>
      </div>
      {running && <p className="mt-2 text-sm text-slate-500">Running… ({job?.status})</p>}
    </Card>
  );
}

function OutcomeView({ o }: { o: C5Outcome }) {
  if (o.status !== "succeeded" || !o.result) return <Alert>{o.error ?? `Evaluation ${o.status}.`}</Alert>;
  const r = o.result;
  const v = VERDICT[r.verdict] ?? { label: r.verdict, tone: "slate" as const };
  return (
    <>
      <Card title={o.kind === "SIMULATED" ? `Simulated outcome · ${r.scenario?.name}` : "Observed outcome"}
        icon={o.kind === "SIMULATED" ? FlaskConical : Eye}
        actions={<div className="flex gap-2"><Badge tone="violet">{r.label}</Badge><Badge tone={v.tone}>{v.label}</Badge></div>}>
        {o.kind === "SIMULATED" ? <Simulated r={r} /> : <Observed r={r} />}
        <p className="mt-4 flex gap-2 rounded-xl bg-amber-50 p-3 text-xs text-amber-900">
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />{r.caveat}
        </p>
        <p className="mt-2 flex items-center gap-1 font-mono text-[11px] text-slate-400" title={o.content_hash ?? ""}>
          <Hash className="h-3 w-3" aria-hidden /> {o.content_hash?.slice(0, 16)}… · {r.engine_version} · {r.seconds}s
        </p>
      </Card>
      {r.execution.length > 0 && (
        <Card title="Orders as replayed" icon={Activity}>
          <Table head={["Action", "Product", "Status", "Order day", "Qty", "Delivery delay", "Delivered share"]}>
            {r.execution.map((x) => (
              <tr key={x.seq}>
                <Td>{x.seq}</Td><Td>{x.sku}</Td><Td>{x.status.replace(/_/g, " ")}</Td><Td>{x.day ?? "—"}</Td><Td>{x.qty ?? "—"}</Td>
                <Td>{x.delivery_delay ?? "—"}</Td><Td>{x.delivered_share !== undefined && x.delivered_share !== null ? pct(x.delivered_share, 0) : "—"}</Td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </>
  );
}

/** Red when the difference is worse than predicted, mint when better, plain when equal. */
const tone = (diff: number, lowerIsBetter: boolean) =>
  Math.abs(diff) < 1e-9 ? "" : (diff > 0) !== lowerIsBetter ? "text-brand-700" : "text-red-600";

function Simulated({ r }: { r: C5OutcomeResult }) {
  const p = r.predicted!, z = r.realised!, b = r.baseline!, vb = r.vs_baseline!;
  const rows: [string, keyof typeof p, (x: number) => string][] = [
    ["Contribution", "profit", money], ["Fill rate", "fill_rate", (x) => pct(x)], ["Lowest cash", "lowest_cash", money],
    ["End cash", "end_cash", money], ["Days below reserve", "breach_days", (x) => x.toFixed(1)], ["Lost units", "lost_units", (x) => x.toFixed(0)],
  ];
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 70, right: 16, top: 30, bottom: 28 }, legend: { top: 0 },
    tooltip: { trigger: "axis", valueFormatter: (v) => money(v as number) },
    xAxis: { type: "category", data: (r.predicted_cash ?? []).map((_, i) => `D${i}`), axisLabel: { color: CHART.axis } },
    yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: CHART.grid } },
      axisLabel: { color: CHART.axis, formatter: (v: number) => `${(v / 1e5).toFixed(1)}L` } },
    series: [
      { name: "Predicted", type: "line", symbol: "none", data: r.predicted_cash, lineStyle: { color: CHART.ink, type: "dashed", width: 1.4 }, itemStyle: { color: CHART.ink } },
      { name: "Decision (median)", type: "line", symbol: "none", data: r.cash_p50, lineStyle: { color: CHART.mint, width: 2.2 }, itemStyle: { color: CHART.mint } },
      { name: "Baseline rule (median)", type: "line", symbol: "none", data: r.baseline_cash_p50, lineStyle: { color: "#94a3b8", width: 1.4 }, itemStyle: { color: "#94a3b8" } },
      { name: "Reserve", type: "line", symbol: "none", data: (r.predicted_cash ?? []).map(() => r.cash_floor), lineStyle: { color: CHART.red, type: "dotted" }, itemStyle: { color: CHART.red } },
    ],
  }), [r]);
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">{r.runs} runs, seed {r.seed}. {r.method}</p>
      <Table head={["Metric", "Predicted", "Decision (mean)", "Difference", "Baseline rule (mean)", "Decision − baseline (95 % interval)"]}>
        {rows.map(([label, k, f]) => {
          const ci = vb[k];
          return (
            <tr key={k}>
              <Td className="font-medium">{label}</Td><Td>{f(p[k])}</Td><Td>{f(z[k])}</Td>
              <Td className={tone(z[k] - p[k], k === "breach_days" || k === "lost_units")}>
                {k === "fill_rate" ? `${signed((z[k] - p[k]) * 100, (v) => v.toFixed(1))} pts` : signed(z[k] - p[k], f)}</Td>
              <Td>{f(b[k])}</Td>
              <Td>{k === "fill_rate" ? `${signed(ci.mean * 100, (v) => v.toFixed(1))} pts` : signed(ci.mean, f)}
                {ci.low !== null && ci.high !== null && <span className="text-xs text-slate-500"> [{k === "fill_rate" ? `${(ci.low * 100).toFixed(1)}, ${(ci.high * 100).toFixed(1)}` : `${f(ci.low)}, ${f(ci.high)}`}]</span>}</Td>
            </tr>
          );
        })}
      </Table>
      <EChart option={option} height={250} ariaLabel="Predicted cash, median simulated cash of the decision and of the baseline rule" />
      <p className="text-xs text-slate-500">Baseline: {r.baseline_policy}. Runs below the reserve: {pct(r.runs_with_breach, 0)}.</p>
    </div>
  );
}

function Waterfall({ w, units }: { w: C5Waterfall; units?: boolean }) {
  const f = units ? (x: number) => `${Math.round(x).toLocaleString()} units` : money;
  const steps = [
    { name: "Predicted", v: w.predicted, total: true }, { name: "Execution", v: w.execution_effect },
    { name: "Demand", v: w.demand_effect }, { name: "Unexplained", v: w.unexplained }, { name: "Observed", v: w.observed, total: true },
  ];
  let run = 0;
  const base: number[] = [], up: number[] = [], down: number[] = [];
  for (const s of steps) {
    if (s.total) { base.push(0); up.push(s.v); down.push(0); run = s.v; continue; }
    const next = run + s.v;
    base.push(Math.min(run, next)); up.push(s.v >= 0 ? s.v : 0); down.push(s.v < 0 ? -s.v : 0); run = next;
  }
  const lo = Math.min(...steps.filter((s) => s.total).map((s) => s.v), ...base.filter((x, i) => !steps[i].total));
  const option: EChartsOption = {
    grid: { left: 80, right: 16, top: 16, bottom: 28 }, tooltip: { trigger: "axis",
      formatter: (ps: unknown) => { const i = (ps as { dataIndex: number }[])[0].dataIndex; return `${steps[i].name}: ${steps[i].total ? f(steps[i].v) : signed(steps[i].v, f)}`; } },
    xAxis: { type: "category", data: steps.map((s) => s.name), axisLabel: { color: CHART.axis } },
    yAxis: { type: "value", min: units ? 0 : Math.floor(lo * 0.98), splitLine: { lineStyle: { color: CHART.grid } },
      axisLabel: { color: CHART.axis, formatter: (v: number) => (units ? String(v) : `${(v / 1e5).toFixed(1)}L`) } },
    series: [
      { type: "bar", stack: "w", data: base, itemStyle: { color: "transparent" }, silent: true },
      { type: "bar", stack: "w", data: up, itemStyle: { color: CHART.mint } },
      { type: "bar", stack: "w", data: down, itemStyle: { color: CHART.red } },
    ],
  };
  return (
    <div>
      <p className="text-sm font-medium">{units ? "Units sold" : "Cash"} through {w.date}</p>
      <EChart option={option} height={220} ariaLabel={`${units ? "Units sold" : "Cash"}: predicted, execution effect, demand effect, unexplained, observed`} />
      <p className="text-xs text-slate-600">Predicted {f(w.predicted)} · execution {signed(w.execution_effect, f)} · demand {signed(w.demand_effect, f)} ·
        unexplained {signed(w.unexplained, f)} · observed {f(w.observed)}</p>
    </div>
  );
}

function Observed({ r }: { r: C5OutcomeResult }) {
  if (r.verdict === "NO_OBSERVATIONS") return <p className="text-sm text-slate-700">{r.message}</p>;
  const cash = r.waterfalls?.find((w) => w.metric === "cash");
  const units = r.waterfalls?.find((w) => w.metric === "units_sold");
  const mb = r.matched_baseline!;
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">{r.observed_days} of {r.window?.horizon_days} days observed (through {r.observed_through}).
        The gap is split by replaying the model: first the orders as executed, then the observed demand; the rest is unexplained.
        Products with no imported sales are replayed on forecast and left out of unit totals.</p>
      <div className="grid gap-4 md:grid-cols-2">
        {cash ? <Waterfall w={cash} /> : <p className="text-sm text-slate-500">No cash balance was imported for the observed period.</p>}
        {units && <Waterfall w={units} units />}
      </div>
      <Table head={["Product", "Forecast demand", "Observed sales", "Forecast error", "Predicted sold", "Replayed sold", "Stock: predicted / observed"]}>
        {r.per_sku!.map((x) => (
          <tr key={x.sku}>
            <Td className="font-medium">{x.sku}</Td><Td>{x.forecast_demand.toFixed(0)}</Td>{x.observed_sales === null || x.forecast_error === null
              ? <><Td className="text-slate-400">not imported</Td><Td className="text-slate-400">—</Td></>
              : <><Td>{x.observed_sales.toFixed(0)}</Td>
                <Td className={x.forecast_error < 0 ? "text-amber-700" : ""}>{signed(x.forecast_error, (v) => v.toFixed(0))}</Td></>}
            <Td>{x.predicted_sold.toFixed(0)}</Td><Td>{x.replayed_sold.toFixed(0)}</Td>
            <Td>{x.stock_date ? `${x.predicted_stock?.toFixed(0)} / ${x.observed_stock?.toFixed(0)} (${x.stock_date})` : "—"}</Td>
          </tr>
        ))}
      </Table>
      <div className="rounded-xl border border-line p-3 text-sm">
        <p className="font-medium">Matched baseline <Badge tone="violet">{mb.label.replace(/_/g, " ").toLowerCase()}</Badge></p>
        <p className="text-slate-600">{mb.policy}: units sold {mb.baseline.units_sold.toFixed(0)} vs the decision&apos;s {mb.decision.units_sold.toFixed(0)};
          lowest cash {money(mb.baseline.lowest_cash)} vs {money(mb.decision.lowest_cash)}. This is a model counterfactual, not an observation.</p>
      </div>
      <ul className="list-disc space-y-1 pl-5 text-xs text-slate-500">{r.notes?.map((n, i) => <li key={i}>{n}</li>)}</ul>
    </div>
  );
}
