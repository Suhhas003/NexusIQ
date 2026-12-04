"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import type { EChartsOption } from "echarts";
import {
  AlertTriangle, Boxes, CalendarClock, CheckCircle2, CircleDollarSign, FlaskConical, Hash, History, ListOrdered,
  Play, Route, ShieldCheck, Sparkles, XCircle,
} from "lucide-react";
import { Accent } from "@/components/brand";
import { CHART, EChart, fmtMoney as fmtMoney2, fmtNum } from "@/components/chart";
import { StatusBadge, SyntheticBadge, Table, Td, fmtDate } from "@/components/data";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton } from "@/components/ui";
import {
  errorMessage, type C4Alternative, type C4Arm, type C4Inputs, type C4Options, type C4Plan, type C4PlanDetail,
  type C4ScenarioRun, type Intervention, type Job,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";

const ALT_LABEL: Record<string, string> = {
  balanced: "Balanced", cash_conservative: "Cash-conservative", service_first: "Service-first",
  reorder_point_baseline: "Reorder-point rule",
};
const ALT_COLOR: Record<string, string> = {
  balanced: CHART.mint, cash_conservative: "#6366f1", service_first: "#f59e0b", reorder_point_baseline: "#94a3b8",
};
const ACTION_LABEL: Record<string, string> = {
  place_purchase_order: "Order", pay_supplier: "Pay supplier", accept_shortfall: "Accept shortfall", no_order: "No order",
};
/** Whole currency units: plan figures are estimates, paise would be false precision. */
const fmtMoney = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtMoney2(Math.round(v)).replace(/\.00$/, ""));
const pct = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`);

export default function PlannerPage() {
  const { api, can } = useAuth();
  const canRun = can("decision:create");
  const [list, setList] = useState<C4Plan[] | null>(null);
  const [plan, setPlan] = useState<C4PlanDetail | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [altKey, setAltKey] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    try { setList((await api.plans(30, 0)).items); } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  const open = useCallback(async (id: string) => {
    setError(null);
    try {
      const d = await api.plan(id);
      setPlan(d);
      setAltKey(d.recommended ?? d.result?.alternatives[0]?.key ?? null);
      window.history.replaceState(null, "", `/app/planner?id=${id}`);
    } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  useEffect(() => {
    loadList();
    const id = new URLSearchParams(window.location.search).get("id");
    if (id) open(id);
  }, [loadList, open]);

  async function run(start: () => Promise<Job>, then: (done: Job) => Promise<void>) {
    setError(null);
    try {
      const done = await waitForJob(api.job, await start(), setJob);
      if (done.status === "failed") setError(`Run failed: ${done.error}`);
      await then(done);
    } catch (e) { setError(errorMessage(e)); }
  }
  const running = job !== null && (job.status === "queued" || job.status === "running");
  const r = plan?.result ?? null;
  const alt = r?.alternatives.find((a) => a.key === altKey) ?? null;

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C4</Badge>{plan && <SyntheticBadge synthetic={plan.is_synthetic} />}</>}
        title={<>Planner &amp; <Accent>scenarios</Accent></>}
        subtitle="An ordered replenishment plan that keeps the cash reserve, respects supplier limits — and what happens to it when deliveries, customers or demand don't behave."
      />
      {error && <Alert>{error}</Alert>}
      {!canRun && <Alert kind="info">Your role can view plans but not create or stress-test them.</Alert>}

      <div className="grid gap-6 lg:grid-cols-[330px_minmax(0,1fr)]">
        <div className="space-y-6">
          <PlanForm canRun={canRun} running={running} job={job} onRun={(body) => run(() => api.optimizePlan(body),
            async (done) => { await loadList(); const id = (done.result as { plan_id?: string } | null)?.plan_id; if (id) await open(id); })} />
          <Runs list={list} selectedId={plan?.id} onOpen={open} />
        </div>
        <div className="min-w-0 space-y-6">
          {!plan ? (running ? <Skeleton className="h-72" /> : <Empty />)
            : plan.status !== "succeeded" || !r ? <Alert>{plan.error ?? `Plan ${plan.status}.`}</Alert> : (
              <>
                <Summary plan={plan} />
                <Alternatives alts={r.alternatives} selected={altKey} onSelect={setAltKey} />
                {alt && <CashChart alts={r.alternatives} selected={alt} start={r.inputs.start} />}
                {alt && <Actions alt={alt} />}
                {alt && <Checks alt={alt} />}
                {alt && <StockChart alt={alt} start={r.inputs.start} />}
                <Stress plan={plan} altKey={altKey} canRun={canRun} running={running} job={job}
                  onRun={(body) => run(() => api.simulatePlan(plan.id, body), async () => { await open(plan.id); })} />
                {alt && <Decide plan={plan} alt={alt} />}
                <InputsCard inputs={r.inputs} assumptions={r.assumptions} warnings={r.warnings} excluded={r.excluded} />
              </>
            )}
        </div>
      </div>
    </div>
  );
}

/** C5: put the selected alternative forward for approval as a Decision Assurance Record. */
function Decide({ plan, alt }: { plan: C4PlanDetail; alt: C4Alternative }) {
  const { api, can } = useAuth();
  const [rationale, setRationale] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!can("decision:create") || alt.kind === "baseline") return null;
  const tested = plan.scenario_runs.some((s) => s.alternative_key === alt.key && s.status === "succeeded");
  async function create() {
    setBusy(true); setErr(null);
    try {
      const d = await api.createDecision({ plan_id: plan.id, alternative: alt.key, rationale: rationale.trim() || undefined });
      window.location.assign(`/app/decisions?id=${d.id}`);
    } catch (e) { setErr(errorMessage(e)); setBusy(false); }
  }
  return (
    <Card title="Put forward for approval" icon={ShieldCheck}>
      <p className="text-sm text-slate-600">Creates a Decision Assurance Record for <b>{ALT_LABEL[alt.key]}</b>: it cites this plan
        {tested ? ", its latest stress test" : ""} and the latest evidence evaluations by hash, and goes to the approval queue.
        {!tested && <span className="text-amber-700"> This alternative has not been stress-tested; approvers will see a warning.</span>}
        {!alt.feasible && <span className="text-red-600"> It fails a constraint, so it cannot be approved as it is.</span>}</p>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        <div className="min-w-64 flex-1"><Field id="dec-rationale" label="Rationale (optional)" value={rationale} maxLength={4000}
          onChange={(e) => setRationale(e.target.value)} placeholder="Why this alternative" /></div>
        <Button disabled={busy || plan.stale} onClick={create}>{busy ? "Creating…" : "Create decision record"}</Button>
      </div>
      {plan.stale && <p className="mt-2 text-xs text-amber-700">The data changed after this plan was made; build a new plan first.</p>}
      {err && <p className="mt-2 text-sm text-red-600">{err}</p>}
    </Card>
  );
}

function Empty() {
  return (
    <Card>
      <div className="flex flex-col items-center gap-2 py-12 text-center text-slate-500">
        <Route className="h-10 w-10 text-brand-400" aria-hidden />
        <p className="font-medium text-ink">No plan selected</p>
        <p className="max-w-md text-sm">Set the horizon, service target and any expected demand change, then build a plan.
          NexusIQ compares three optimised alternatives with a reorder-point rule and explains any constraint it cannot meet.</p>
      </div>
    </Card>
  );
}

// ---------- form ----------

function PlanForm({ canRun, running, job, onRun }: { canRun: boolean; running: boolean; job: Job | null;
  onRun: (b: Parameters<ReturnType<typeof useAuth>["api"]["optimizePlan"]>[0]) => void }) {
  const { api } = useAuth();
  const [inputs, setInputs] = useState<C4Inputs | null>(null);
  const [promos, setPromos] = useState<Intervention[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [horizon, setHorizon] = useState("42");
  const [uplift, setUplift] = useState("0");
  const [service, setService] = useState("95");
  const [minCash, setMinCash] = useState("");
  const [buffer, setBuffer] = useState("0");
  const [budget, setBudget] = useState("");
  const [promo, setPromo] = useState("");
  const [skus, setSkus] = useState<string[] | null>(null);

  useEffect(() => {
    api.planInputs({ horizon_days: 42 }).then((i) => { setInputs(i); setSkus(i.products.map((p) => p.sku)); })
      .catch((e) => setErr(errorMessage(e)));
    api.interventions(50, 0).then((p) => setPromos(p.items.filter((i) => i.source === "org_data" &&
      i.status === "succeeded" && i.label !== "INSUFFICIENT_DATA"))).catch(() => setPromos([]));
  }, [api]);

  function submit(e: FormEvent) {
    e.preventDefault();
    onRun({ horizon_days: Number(horizon), demand_uplift: Number(uplift) / 100, service_level: Number(service) / 100,
      min_cash: minCash ? Number(minCash) : null, cash_buffer: Number(buffer) / 100, budget: budget ? Number(budget) : null,
      skus, intervention_id: promo || null });
  }
  return (
    <Card title="Plan settings" icon={CalendarClock}>
      {err && <Alert>{err}</Alert>}
      {!inputs ? (err ? null : <Skeleton className="h-64" />) : (
        <form onSubmit={submit} className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <Field id="p-h" label="Horizon (days)" type="number" min={14} max={56} value={horizon} onChange={(e) => setHorizon(e.target.value)} />
            <Field id="p-s" label="Service level (%)" type="number" min={50} max={100} value={service} onChange={(e) => setService(e.target.value)} />
            <Field id="p-u" label="Demand change (%)" type="number" min={-90} max={300} value={uplift} onChange={(e) => setUplift(e.target.value)} />
            <Field id="p-b" label="Extra reserve (%)" type="number" min={0} max={200} value={buffer} onChange={(e) => setBuffer(e.target.value)} />
            <Field id="p-m" label="Minimum cash" type="number" min={0} placeholder={fmtNum(inputs.min_cash)} value={minCash} onChange={(e) => setMinCash(e.target.value)} />
            <Field id="p-g" label="Purchase budget" type="number" min={1} placeholder="no limit" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </div>
          <Select id="p-promo" label="Include a promotion (C3)" value={promo} onChange={(e) => setPromo(e.target.value)}>
            <option value="">None</option>
            {promos.map((i) => (
              <option key={i.id} value={i.id}>{i.target_sku} · {i.label === "CAUSAL_ESTIMATE" ? "causal" : "predictive"} · {fmtDate(i.created_at)}</option>
            ))}
          </Select>
          <fieldset>
            <legend className="mb-1 text-sm font-medium text-slate-700">Products</legend>
            <div className="grid grid-cols-2 gap-x-2 gap-y-1">
              {inputs.products.map((p) => (
                <label key={p.sku} className="flex items-center gap-1.5 text-xs text-slate-600" title={p.name}>
                  <input type="checkbox" className="accent-brand-500" checked={skus?.includes(p.sku) ?? false}
                    onChange={(e) => setSkus((s) => e.target.checked ? [...(s ?? []), p.sku] : (s ?? []).filter((x) => x !== p.sku))} />
                  {p.sku} <span className="text-slate-400">{p.days_of_cover}d</span>
                </label>
              ))}
            </div>
          </fieldset>
          <p className="text-xs text-slate-500">Starts {inputs.start} with {fmtMoney(inputs.cash)} cash; reserve
            {" "}{fmtMoney(inputs.min_cash)}. Days next to each product: stock cover at the current demand rate.</p>
          {canRun && (
            <Button type="submit" className="w-full" disabled={running || !skus?.length}>
              <Play className="h-4 w-4" aria-hidden /> {running ? "Working…" : "Build plan"}
            </Button>
          )}
          {job && running && <p className="text-xs text-slate-500"><StatusBadge status={job.status} /> CP-SAT solves three alternatives; about 10–40 s.</p>}
        </form>
      )}
    </Card>
  );
}

function Runs({ list, selectedId, onOpen }: { list: C4Plan[] | null; selectedId?: string; onOpen: (id: string) => void }) {
  return (
    <Card title="Plans" icon={History}>
      {!list ? <Skeleton className="h-24" /> : list.length === 0 ? <p className="text-sm text-slate-500">No plans yet.</p> : (
        <ul className="-mx-2 max-h-[360px] space-y-1 overflow-y-auto">
          {list.map((p) => (
            <li key={p.id}>
              <button onClick={() => onOpen(p.id)} className={`w-full rounded-xl px-2.5 py-2 text-left transition-colors ${
                p.id === selectedId ? "bg-brand-50 ring-1 ring-brand-200" : "hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">{String(p.params.horizon_days)} days
                    {Number(p.params.demand_uplift) ? ` · demand ${Number(p.params.demand_uplift) > 0 ? "+" : ""}${(Number(p.params.demand_uplift) * 100).toFixed(0)}%` : ""}
                    {p.intervention_id ? " · promo" : ""}</span>
                  {p.outcome ? <Badge tone={p.outcome === "FEASIBLE" ? "green" : "red"}>{p.outcome === "FEASIBLE" ? "Feasible" : "Infeasible"}</Badge>
                    : <StatusBadge status={p.status} />}
                </div>
                <p className="mt-0.5 text-xs text-slate-500">{fmtDate(p.created_at)}{p.stale && <span className="text-amber-700"> · data changed</span>}</p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------- results ----------

const Metric = ({ label, value, tone, small }: { label: string; value: ReactNode; tone?: string; small?: boolean }) => (
  <div className="rounded-xl border border-line bg-white/80 px-3 py-2">
    <p className="text-[11px] text-slate-500">{label}</p>
    <p className={`mt-0.5 font-semibold tracking-tight tnum ${small ? "text-sm" : "text-base"} ${tone ?? "text-ink"}`}>{value}</p>
  </div>
);

function Summary({ plan }: { plan: C4PlanDetail }) {
  const r = plan.result!;
  const rec = r.alternatives.find((a) => a.key === r.recommended);
  const promo = r.inputs.sources.intervention;
  return (
    <section className="card relative overflow-hidden p-6 animate-rise">
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-200/40 blur-3xl" aria-hidden />
      <div className="relative flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={r.status === "FEASIBLE" ? "green" : "red"}>{r.status === "FEASIBLE" ? "Feasible plan" : "No feasible plan"}</Badge>
            <Badge tone="amber">{r.demand_basis === "CAUSAL" ? "Causal demand effect" : "Predictive forecast"}</Badge>
            {promo && <Badge tone="violet">Promotion {promo.days} days · {promo.label === "CAUSAL_ESTIMATE" ? "causal" : "predictive"}</Badge>}
            {plan.stale && <Badge tone="amber">Data changed since this plan</Badge>}
          </div>
          <p className="mt-2 max-w-xl text-sm text-slate-600">{r.status === "FEASIBLE"
            ? <>Recommended: <b>{ALT_LABEL[r.recommended!]}</b>{r.fallback && <>; fallback if conditions worsen: <b>{ALT_LABEL[r.fallback]}</b></>}. {r.label_note}</>
            : "No alternative meets every hard constraint. The least-violation plan and the reasons are shown below."}</p>
        </div>
        <p className="flex items-center gap-1 font-mono text-[11px] text-slate-400" title={plan.content_hash ?? ""}>
          <Hash className="h-3 w-3" aria-hidden /> {plan.content_hash?.slice(0, 16)}… · {r.engine_version} · {r.seconds}s
        </p>
      </div>
      {rec && (
        <div className="relative mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
          <Metric label="Contribution" value={fmtMoney(rec.metrics.contribution)} tone="text-brand-700" />
          <Metric label="Purchase spend" value={fmtMoney(rec.metrics.purchase_spend)} />
          <Metric label="Fill rate" value={pct(rec.metrics.fill_rate, 1)} />
          <Metric label="Lowest cash" value={fmtMoney(rec.metrics.lowest_cash)} />
          <Metric label="Reserve" value={fmtMoney(rec.metrics.cash_floor)} />
        </div>
      )}
      {r.explanation && (
        <div className="relative mt-4 space-y-2 rounded-xl border border-red-200 bg-red-50/70 p-3 text-sm">
          {r.explanation.reasons.map((x, i) => (
            <div key={i} className="flex gap-2 text-red-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <div>{x.message}
                {x.largest_payables && <span className="block text-xs text-red-800">Largest payables: {x.largest_payables
                  .map((p) => `${fmtMoney(p.amount)} on ${p.date}`).join(", ")}</span>}
              </div>
            </div>
          ))}
          {r.explanation.suggestions.length > 0 && (
            <p className="text-xs text-slate-700"><b>Options:</b> {r.explanation.suggestions.join(" · ")}</p>
          )}
        </div>
      )}
    </section>
  );
}

function Alternatives({ alts, selected, onSelect }: { alts: C4Alternative[]; selected: string | null; onSelect: (k: string) => void }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {alts.map((a) => (
        <button key={a.key} onClick={() => onSelect(a.key)} aria-pressed={a.key === selected}
          className={`card p-4 text-left transition-all ${a.key === selected ? "ring-2 ring-brand-400" : "hover:ring-1 hover:ring-brand-200"}`}>
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-medium text-ink">
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: ALT_COLOR[a.key] }} />{ALT_LABEL[a.key] ?? a.key}
            </span>
            {a.feasible ? <CheckCircle2 className="h-4 w-4 text-brand-600" aria-label="feasible" />
              : <XCircle className="h-4 w-4 text-red-500" aria-label="infeasible" />}
          </div>
          <div className="mt-1 flex flex-wrap gap-1">
            {a.recommended && <Badge tone="green">Recommended</Badge>}
            {a.fallback && <Badge tone="violet">Fallback</Badge>}
            {a.kind === "baseline" && <Badge>Baseline</Badge>}
            {a.kind === "least_violation" && <Badge tone="red">Least violation</Badge>}
          </div>
          <dl className="mt-2 grid grid-cols-2 gap-x-2 gap-y-1 text-xs tnum">
            <dt className="text-slate-500">Contribution</dt><dd className="text-right font-medium">{fmtMoney(a.metrics.contribution)}</dd>
            <dt className="text-slate-500">Spend</dt><dd className="text-right">{fmtMoney(a.metrics.purchase_spend)}</dd>
            <dt className="text-slate-500">Fill rate</dt><dd className="text-right">{pct(a.metrics.fill_rate, 1)}</dd>
            <dt className="text-slate-500">Lowest cash</dt><dd className={`text-right ${a.metrics.breach_days ? "text-red-600" : ""}`}>{fmtMoney(a.metrics.lowest_cash)}</dd>
            <dt className="text-slate-500">Order lines</dt><dd className="text-right">{a.metrics.order_lines}</dd>
          </dl>
          <p className="mt-2 text-[11px] leading-4 text-slate-500">{a.description}</p>
        </button>
      ))}
    </div>
  );
}

const dayLabels = (start: string, n: number) => Array.from({ length: n }, (_, i) => {
  const d = new Date(`${start}T00:00:00`); d.setDate(d.getDate() + i); return d.toISOString().slice(5, 10);
});

function CashChart({ alts, selected, start }: { alts: C4Alternative[]; selected: C4Alternative; start: string }) {
  const option = useMemo<EChartsOption>(() => {
    const n = selected.series.cash.length;
    const shown = alts.filter((a) => a.key === selected.key || a.key === "reorder_point_baseline");
    return {
      grid: { left: 70, right: 16, top: 30, bottom: 28 }, tooltip: { trigger: "axis", valueFormatter: (v) => fmtMoney(v as number) },
      legend: { top: 0 },
      xAxis: { type: "category", data: dayLabels(start, n), axisLabel: { color: CHART.axis }, axisLine: { lineStyle: { color: CHART.grid } } },
      yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: CHART.grid } }, axisLabel: { color: CHART.axis, formatter: (v: number) => `${(v / 1e5).toFixed(1)}L` } },
      series: [
        ...shown.map((a) => ({ name: ALT_LABEL[a.key], type: "line" as const, symbol: "none", data: a.series.cash,
          lineStyle: { width: a.key === selected.key ? 2.2 : 1.4, type: a.key === selected.key ? "solid" as const : "dashed" as const, color: ALT_COLOR[a.key] },
          itemStyle: { color: ALT_COLOR[a.key] } })),
        { name: "Reserve", type: "line" as const, symbol: "none", data: Array(n).fill(selected.series.cash_floor),
          lineStyle: { width: 1.2, color: CHART.red, type: "dotted" as const }, itemStyle: { color: CHART.red } },
      ],
    };
  }, [alts, selected, start]);
  return (
    <Card title="Cash path (end of day)" icon={CircleDollarSign}>
      <EChart option={option} height={260} ariaLabel="Projected cash by day for the selected plan, the rule baseline and the reserve" />
      <p className="mt-1 text-xs text-slate-500">Deterministic projection on forecast demand. Supplier payments fall {""}
        on arrival + terms; customer receipts after the collection lag. Liquidity at the horizon end: {fmtMoney(selected.metrics.terminal_liquidity)}.</p>
    </Card>
  );
}

function StockChart({ alt, start }: { alt: C4Alternative; start: string }) {
  const skus = Object.keys(alt.series.inventory);
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 44, right: 12, top: 30, bottom: 28 }, tooltip: { trigger: "axis" }, legend: { top: 0, type: "scroll" },
    xAxis: { type: "category", data: dayLabels(start, alt.series.cash.length), axisLabel: { color: CHART.axis } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: CHART.grid } }, axisLabel: { color: CHART.axis } },
    series: skus.map((k) => ({ name: k, type: "line", symbol: "none", step: "end", data: alt.series.inventory[k], lineStyle: { width: 1.4 } })),
  }) as EChartsOption, [alt, skus, start]);
  return (
    <Card title="Stock by product (end of day)" icon={Boxes}>
      <EChart option={option} height={240} ariaLabel="Projected closing stock per product" />
    </Card>
  );
}

function Actions({ alt }: { alt: C4Alternative }) {
  return (
    <Card title={`Action sequence · ${ALT_LABEL[alt.key]}`} icon={ListOrdered}>
      <Table head={["#", "Date", "Action", "Product", "Supplier", "Qty", "Amount", "Why"]}>
        {alt.actions.map((a) => (
          <tr key={a.seq}>
            <Td>{a.seq}</Td>
            <Td>{a.date ?? "—"}</Td>
            <Td><Badge tone={a.action === "place_purchase_order" ? "brand" : a.action === "pay_supplier" ? "slate"
              : a.action === "accept_shortfall" ? "amber" : "green"}>{ACTION_LABEL[a.action]}</Badge></Td>
            <Td className="font-medium">{a.sku}</Td>
            <Td>{a.supplier}</Td>
            <Td>{a.qty ? fmtNum(a.qty) : "—"}</Td>
            <Td>{a.amount ? fmtMoney(a.amount) : "—"}</Td>
            <Td className="whitespace-normal text-xs text-slate-500">{a.rationale}{a.arrival_date && <> Arrives {a.arrival_date}, pay by {a.payment_date}.</>}</Td>
          </tr>
        ))}
      </Table>
      <p className="mt-2 text-xs text-slate-500">Nothing is executed: approval and execution records come in the next milestone.</p>
    </Card>
  );
}

function Checks({ alt }: { alt: C4Alternative }) {
  return (
    <Card title="Constraint report" icon={ShieldCheck} actions={alt.solver && <span className="text-xs text-slate-500">
      CP-SAT {alt.solver.status.toLowerCase()}{alt.solver.gap !== null && alt.solver.gap !== undefined ? ` · gap ${(alt.solver.gap * 100).toFixed(3)}%` : ""} · {alt.solver.seconds}s</span>}>
      <ul className="space-y-2">
        {alt.checks.map((c) => (
          <li key={c.constraint} className="flex items-start gap-2 text-sm">
            {c.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-label="passed" />
              : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" aria-label="failed" />}
            <span><span className="font-medium text-ink">{c.constraint.replaceAll("_", " ")}</span> — <span className="text-slate-600">{c.detail}</span></span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-slate-500">Checked by an evaluator independent of the solver, which replays the orders day by day.</p>
      {alt.explanation && (
        <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-red-800">{alt.explanation.reasons.map((x, i) => <li key={i}>{x.message}</li>)}</ul>
      )}
    </Card>
  );
}

function Stress({ plan, altKey, canRun, running, job, onRun }: { plan: C4PlanDetail; altKey: string | null; canRun: boolean;
  running: boolean; job: Job | null; onRun: (b: { alternative?: string | null; scenarios: string[]; runs: number; replan: boolean; seed: number }) => void }) {
  const { api } = useAuth();
  const [opts, setOpts] = useState<C4Options | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [runs, setRuns] = useState("5");
  const [replan, setReplan] = useState(true);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => {
    api.planOptions().then((o) => { setOpts(o); setChosen(o.default_scenarios); }).catch(() => setOpts(null));
  }, [api]);
  const shownRuns = plan.scenario_runs.filter((s) => s.alternative_key === altKey);
  const latest: C4ScenarioRun | undefined = shownRuns[shownRuns.length - 1];
  const res = latest?.status === "succeeded" ? latest.result : null;
  const row = res?.scenarios.find((s) => s.scenario === sel) ?? res?.scenarios.find((s) => s.scenario !== "base") ?? res?.scenarios[0];

  return (
    <Card title={`Stress test · ${ALT_LABEL[altKey ?? ""] ?? altKey}`} icon={FlaskConical}
      actions={res && <Badge tone="violet">Simulated</Badge>}>
      {opts && canRun && (
        <form className="mb-4 space-y-3" onSubmit={(e) => { e.preventDefault(); onRun({ alternative: altKey, scenarios: chosen, runs: Number(runs), replan, seed: 0 }); }}>
          <div className="flex flex-wrap gap-1.5">
            {opts.scenarios.map((s) => (
              <label key={s.key} title={s.name} className={`cursor-pointer rounded-full border px-2.5 py-1 text-xs transition-colors ${
                chosen.includes(s.key) ? "border-brand-300 bg-brand-50 text-brand-800" : "border-line text-slate-500 hover:text-ink"}`}>
                <input type="checkbox" className="sr-only" checked={chosen.includes(s.key)}
                  onChange={(e) => setChosen((c) => e.target.checked ? [...c, s.key] : c.filter((x) => x !== s.key))} />
                {s.key.replaceAll("_", " ")}
              </label>
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-28"><Field id="st-runs" label="Runs each" type="number" min={1} max={20} value={runs} onChange={(e) => setRuns(e.target.value)} /></div>
            <label className="mb-2 flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" className="accent-brand-500" checked={replan} onChange={(e) => setReplan(e.target.checked)} /> Compare with replanning
            </label>
            <Button type="submit" disabled={running || chosen.length === 0}>
              <Play className="h-4 w-4" aria-hidden /> {running ? "Simulating…" : "Run stress test"}
            </Button>
          </div>
          {job && running && <p className="text-xs text-slate-500"><StatusBadge status={job.status} /> SimPy replays every run; replanning re-solves CP-SAT from the realised state. About 10–90 s.</p>}
        </form>
      )}
      {latest?.status === "failed" && <Alert>{latest.error}</Alert>}
      {!res ? <p className="text-sm text-slate-500">No stress test for this alternative yet.</p> : (
        <>
          <Table head={["Scenario", "Contribution (mean · 5th pct)", "Fill rate", "Runs below reserve", "Lowest cash (worst)", "Replans", ""]}>
            {res.scenarios.map((s) => (
              <tr key={s.scenario} className={s.scenario === row?.scenario ? "bg-brand-50/50" : ""}>
                <Td className="whitespace-normal"><span className="font-medium">{s.scenario.replaceAll("_", " ")}</span>
                  <br /><span className="text-xs text-slate-500">{s.name}</span></Td>
                <Td><ArmPair a={s.as_planned} b={s.replanned} f={(x) => `${fmtMoney(x.profit_mean)} · ${fmtMoney(x.profit_p05)}`} /></Td>
                <Td><ArmPair a={s.as_planned} b={s.replanned} f={(x) => pct(x.fill_rate_mean, 1)} /></Td>
                <Td><ArmPair a={s.as_planned} b={s.replanned} f={(x) => pct(x.runs_with_breach)} warn={(x) => x.runs_with_breach > 0} /></Td>
                <Td><ArmPair a={s.as_planned} b={s.replanned} f={(x) => fmtMoney(x.lowest_cash_worst)} warn={(x) => x.lowest_cash_worst < res.cash_floor} /></Td>
                <Td>{s.replanned ? `${s.replanned.replans_mean.toFixed(1)}${s.replanned.replan_success !== null ? ` · ${pct(s.replanned.replan_success)} ok` : ""}` : "—"}</Td>
                <Td><button className="text-xs text-brand-700 hover:underline" onClick={() => setSel(s.scenario)}>chart</button></Td>
              </tr>
            ))}
          </Table>
          <p className="mt-2 text-xs text-slate-500">Each cell: <b>as planned</b> / <span className="text-brand-700">with replanning</span>. {res.runs} run(s) per scenario on
            the same random demand. Worst 5th-percentile contribution: {res.worst_case.scenario.replaceAll("_", " ")} ({fmtMoney(res.worst_case.profit_p05)}). {res.method}</p>
          {row && <FanChart row={row} floor={res.cash_floor} start={plan.result!.inputs.start} />}
          {row?.replanned?.example_replans.length ? (
            <div className="mt-3 rounded-xl border border-line bg-white/70 p-3 text-xs text-slate-600">
              <p className="mb-1 flex items-center gap-1 font-medium text-ink"><Sparkles className="h-3.5 w-3.5 text-brand-500" /> Replanning in one run</p>
              <ul className="space-y-0.5">{row.replanned.example_replans.map((x, i) => (
                <li key={i}>Day {x.day}: {x.trigger} → projection failed {x.failed_checks.join(", ").replaceAll("_", " ")}; re-solved with {x.new_orders} order(s){x.new_plan_feasible ? "" : " (still infeasible)"}.</li>
              ))}</ul>
            </div>
          ) : null}
        </>
      )}
    </Card>
  );
}

function ArmPair({ a, b, f, warn }: { a: C4Arm; b: C4Arm | null; f: (x: C4Arm) => string; warn?: (x: C4Arm) => boolean }) {
  return (
    <span className="tnum">
      <span className={warn?.(a) ? "text-red-600" : ""}>{f(a)}</span>
      {b && <><span className="text-slate-300"> / </span><span className={warn?.(b) ? "text-red-600" : "text-brand-700"}>{f(b)}</span></>}
    </span>
  );
}

function FanChart({ row, floor, start }: { row: NonNullable<C4ScenarioRun["result"]>["scenarios"][number]; floor: number; start: string }) {
  const option = useMemo<EChartsOption>(() => {
    const n = row.as_planned.cash_p50.length;
    const s: EChartsOption["series"] = [
      { name: "As planned (median)", type: "line", symbol: "none", data: row.as_planned.cash_p50, lineStyle: { color: "#94a3b8", width: 1.6 }, itemStyle: { color: "#94a3b8" } },
      { name: "As planned (5th pct)", type: "line", symbol: "none", data: row.as_planned.cash_p05, lineStyle: { color: "#94a3b8", width: 1, type: "dashed" }, itemStyle: { color: "#94a3b8" } },
    ];
    if (row.replanned) {
      s.push({ name: "Replanned (median)", type: "line", symbol: "none", data: row.replanned.cash_p50, lineStyle: { color: CHART.mint, width: 2 }, itemStyle: { color: CHART.mint } });
      s.push({ name: "Replanned (5th pct)", type: "line", symbol: "none", data: row.replanned.cash_p05, lineStyle: { color: CHART.mint, width: 1, type: "dashed" }, itemStyle: { color: CHART.mint } });
    }
    s.push({ name: "Reserve", type: "line", symbol: "none", data: Array(n).fill(floor), lineStyle: { color: CHART.red, type: "dotted", width: 1.2 }, itemStyle: { color: CHART.red } });
    return {
      grid: { left: 70, right: 16, top: 34, bottom: 28 }, tooltip: { trigger: "axis", valueFormatter: (v) => fmtMoney(v as number) },
      legend: { top: 0, type: "scroll" },
      xAxis: { type: "category", data: dayLabels(start, n), axisLabel: { color: CHART.axis } },
      yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: CHART.grid } }, axisLabel: { color: CHART.axis, formatter: (v: number) => `${(v / 1e5).toFixed(1)}L` } },
      series: s,
    };
  }, [row, floor, start]);
  return (
    <div className="mt-4">
      <p className="mb-1 text-sm font-medium text-ink">Cash under “{row.name}”</p>
      <EChart option={option} height={240} ariaLabel={`Simulated cash paths under ${row.name}`} />
    </div>
  );
}

function InputsCard({ inputs, assumptions, warnings, excluded }: { inputs: C4Inputs; assumptions: string[]; warnings: string[];
  excluded: { sku: string; reason: string }[] }) {
  return (
    <Card title="Inputs and assumptions" icon={CalendarClock}>
      <Table head={["Product", "Supplier", "On hand", "Demand/day", "Cover", "Lead", "Terms", "Cost", "Price"]}>
        {inputs.products.map((p) => (
          <tr key={p.sku}>
            <Td className="font-medium" >{p.sku}</Td><Td>{p.supplier}</Td><Td>{fmtNum(p.on_hand)}</Td>
            <Td>{p.demand_per_day.toFixed(2)}</Td><Td>{p.days_of_cover ?? "—"}d</Td>
            <Td><span title={p.sources.lead}>{p.lead_days}d{p.sources.lead?.startsWith("median") ? "*" : ""}</span></Td>
            <Td><span title={p.sources.terms}>{p.terms_days}d{p.sources.terms?.startsWith("median") || p.sources.terms?.startsWith("assumed") ? "*" : ""}</span></Td>
            <Td>{fmtMoney(p.unit_cost)}</Td><Td>{fmtMoney(p.price)}{p.promo_price < p.price && <span className="text-xs text-violet-700"> ({fmtMoney(p.promo_price)} promo)</span>}</Td>
          </tr>
        ))}
      </Table>
      <p className="mt-2 text-xs text-slate-500">* observed from transactions, not declared. Cash {fmtMoney(inputs.cash)} on {inputs.start};
        open receivables {fmtMoney(inputs.known_flows_in)}, payables {fmtMoney(inputs.known_flows_out)}; customers pay after {inputs.collect_lag_days} days.
        Supplier capacity: {inputs.suppliers.map((s) => `${s.code} ${s.capacity_week === null ? "unconstrained" : `${fmtNum(s.capacity_week)}/week`}`).join(", ")}.</p>
      {warnings.length > 0 && <div className="mt-3"><Alert kind="warning">{warnings.join(" ")}</Alert></div>}
      {excluded.length > 0 && <p className="mt-2 text-xs text-amber-800">Excluded: {excluded.map((x) => `${x.sku} (${x.reason})`).join("; ")}</p>}
      <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-slate-600">{assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
    </Card>
  );
}
