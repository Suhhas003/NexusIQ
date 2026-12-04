"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import type { EChartsOption } from "echarts";
import {
  Beaker, CheckCircle2, CircleSlash, FlaskConical, GitBranch, Hash, History, LineChart, Play, Scale, ShieldCheck,
  Sigma, TrendingUp, XCircle,
} from "lucide-react";
import { Accent } from "@/components/brand";
import { CHART, EChart, fmtMoney, fmtNum } from "@/components/chart";
import { StatusBadge, SyntheticBadge, Table, Td, fmtDate } from "@/components/data";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton, type Tone } from "@/components/ui";
import {
  errorMessage, type C3Candidates, type C3Estimate, type C3Label, type C3Result, type C3Role, type Intervention,
  type InterventionDetail, type Job,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";

const LABEL: Record<C3Label, { text: string; tone: Tone; help: string }> = {
  CAUSAL_ESTIMATE: { text: "Causal estimate", tone: "green",
    help: "Identification assumptions confirmed and every check passed." },
  PREDICTIVE_ESTIMATE: { text: "Predictive estimate", tone: "amber",
    help: "An adjusted association. Usable for scenarios, not as proof of cause." },
  INSUFFICIENT_DATA: { text: "Insufficient data", tone: "red", help: "Too few promoted or other days to estimate." },
};
const ROLE_LABEL: Record<C3Role, string> = { target: "Promoted product", substitute: "Substitute", complement: "Complement" };
const EST_LABEL: Record<string, string> = { naive: "Naive difference", backdoor: "Backdoor regression", dml: "Double ML" };
const EST_COLOR: Record<string, string> = { naive: "#94a3b8", backdoor: "#4fcb98", dml: "#1f9268" };
const ROLE_COLOR: Record<C3Role, string> = { target: CHART.mint, substitute: "#f59e0b", complement: "#6366f1" };
const n2 = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : v.toFixed(d));

export default function InterventionsPage() {
  const { api, can } = useAuth();
  const canRun = can("decision:create");
  const [tab, setTab] = useState<"org" | "bench">("org");
  const [list, setList] = useState<Intervention[] | null>(null);
  const [selected, setSelected] = useState<InterventionDetail | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    try { setList((await api.interventions(30, 0)).items); } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  const open = useCallback(async (id: string) => {
    setError(null);
    try {
      const d = await api.intervention(id);
      setSelected(d);
      setTab(d.source === "synthetic_benchmark" ? "bench" : "org");
      window.history.replaceState(null, "", `/app/interventions?id=${id}`);
    } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  useEffect(() => {
    loadList();
    const id = new URLSearchParams(window.location.search).get("id");
    if (id) open(id);
  }, [loadList, open]);

  async function run(start: () => Promise<Job>) {
    setError(null);
    try {
      const done = await waitForJob(api.job, await start(), setJob);
      await loadList();
      const id = (done.result as { intervention_id?: string } | null)?.intervention_id;
      if (done.status === "failed") setError(`Run failed: ${done.error}`);
      if (id) await open(id);
    } catch (e) { setError(errorMessage(e)); }
  }
  const running = job !== null && (job.status === "queued" || job.status === "running");
  const shown = selected && (tab === "bench") === (selected.source === "synthetic_benchmark") ? selected : null;

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C3</Badge>{shown && <SyntheticBadge synthetic={shown.is_synthetic} />}</>}
        title={<>Intervention <Accent>workbench</Accent></>}
        subtitle="What does a promotional price cut really do — to the promoted product, the one it cannibalises and the one bought with it?"
        actions={
          <div role="tablist" aria-label="Mode" className="flex rounded-xl border border-line bg-white p-0.5 text-sm shadow-sm">
            {([["org", "Your data", LineChart], ["bench", "Ground-truth benchmark", FlaskConical]] as const).map(([k, l, I]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={`inline-flex items-center gap-1.5 rounded-[10px] px-3 py-1.5 transition-all ${
                  tab === k ? "bg-brand-50 font-medium text-brand-800 ring-1 ring-brand-200" : "text-slate-500 hover:text-ink"}`}>
                <I className="h-4 w-4" aria-hidden />{l}
              </button>
            ))}
          </div>
        }
      />
      {error && <Alert>{error}</Alert>}
      {!canRun && <Alert kind="info">Your role can view analyses but not start them.</Alert>}

      <div className="grid gap-6 lg:grid-cols-[330px_minmax(0,1fr)]">
        <div className="space-y-6">
          {tab === "org"
            ? <OrgForm canRun={canRun} running={running} job={job} onRun={(b) => run(() => api.estimateIntervention(b))} />
            : <BenchForm canRun={canRun} running={running} job={job} onRun={(b) => run(() => api.runBenchmark(b))} />}
          <HistoryList list={list?.filter((i) => (tab === "bench") === (i.source === "synthetic_benchmark")) ?? null}
            selectedId={selected?.id} onOpen={open} />
        </div>
        <div className="min-w-0 space-y-6">
          {!shown ? (
            running ? <Skeleton className="h-72" /> : (
              <Card>
                <div className="flex flex-col items-center gap-2 py-12 text-center text-slate-500">
                  <Beaker className="h-10 w-10 text-brand-400" aria-hidden />
                  <p className="font-medium text-ink">{tab === "org" ? "No analysis selected" : "No benchmark selected"}</p>
                  <p className="max-w-md text-sm">{tab === "org"
                    ? "Pick a promoted product and run an analysis on your committed sales. Each run is stored with a content hash."
                    : "Simulate a store panel where the true effects are known, and see which estimators recover them."}</p>
                </div>
              </Card>
            )
          ) : shown.status !== "succeeded" || !shown.result ? (
            <Alert>{shown.error ?? `Run ${shown.status}.`}</Alert>
          ) : shown.source === "synthetic_benchmark" ? (
            <BenchmarkView d={shown} r={shown.result} />
          ) : (
            <OrgView d={shown} r={shown.result} />
          )}
        </div>
      </div>
    </div>
  );
}

// ---------- forms ----------

type OrgBody = Parameters<ReturnType<typeof useAuth>["api"]["estimateIntervention"]>[0];

function OrgForm({ canRun, running, job, onRun }: { canRun: boolean; running: boolean; job: Job | null;
  onRun: (b: OrgBody) => void }) {
  const { api } = useAuth();
  const [cands, setCands] = useState<C3Candidates | null>(null);
  const [target, setTarget] = useState("");
  const [sub, setSub] = useState("");
  const [comp, setComp] = useState("");
  const [threshold, setThreshold] = useState("5");
  const [days, setDays] = useState("14");
  const [adj, setAdj] = useState<string[]>(["weekday", "trend"]);
  const [confirmed, setConfirmed] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.interventionCandidates(Number(threshold) / 100 || 0.05).then((c) => {
      setCands(c);
      if (!target && c.items[0]) {
        setTarget(c.items[0].sku); setSub(c.items[0].substitute_sku ?? ""); setComp(c.items[0].complement_sku ?? "");
      }
    }).catch((e) => setErr(errorMessage(e)));
  }, [api, threshold]); // eslint-disable-line react-hooks/exhaustive-deps

  function pick(sku: string) {
    setTarget(sku);
    const c = cands?.items.find((x) => x.sku === sku);
    setSub(c?.substitute_sku ?? ""); setComp(c?.complement_sku ?? "");
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    onRun({ target_sku: target.trim(), substitute_sku: sub.trim() || null, complement_sku: comp.trim() || null,
      price_cut_threshold: Number(threshold) / 100, adjustment: adj, assumptions_confirmed: confirmed,
      promotion_days: Number(days) });
  }
  return (
    <Card title="Promotion to analyse" icon={TrendingUp}>
      {err && <Alert>{err}</Alert>}
      {!cands ? <Skeleton className="h-64" /> : (
        <form onSubmit={submit} className="space-y-3">
          {cands.items.length === 0 ? (
            <p className="text-sm text-slate-500">No product in your committed sales has days sold at least {threshold}% below its usual price.</p>
          ) : (
            <Select id="c3-target" label="Promoted product" value={target} onChange={(e) => pick(e.target.value)}>
              {cands.items.map((c) => (
                <option key={c.sku} value={c.sku}>{c.sku}{c.name ? ` · ${c.name}` : ""} ({c.price_cut_days} cut days)</option>
              ))}
            </Select>
          )}
          <div className="grid grid-cols-2 gap-2">
            <Field id="c3-sub" label="Substitute" value={sub} placeholder="none" onChange={(e) => setSub(e.target.value)} />
            <Field id="c3-comp" label="Complement" value={comp} placeholder="none" onChange={(e) => setComp(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Field id="c3-thr" label="Price cut ≥ (%)" type="number" min={1} max={80} value={threshold}
              onChange={(e) => setThreshold(e.target.value)} />
            <Field id="c3-days" label="Planned days" type="number" min={1} max={120} value={days}
              onChange={(e) => setDays(e.target.value)} />
          </div>
          <fieldset className="space-y-1.5">
            <legend className="mb-1 text-sm font-medium text-slate-700">Adjust for</legend>
            {Object.entries(cands.adjustments).map(([k, desc]) => (
              <label key={k} className="flex items-start gap-2 text-sm text-slate-600">
                <input type="checkbox" className="mt-0.5 accent-brand-500" checked={adj.includes(k)}
                  onChange={(e) => setAdj((a) => e.target.checked ? [...a, k] : a.filter((x) => x !== k))} />
                <span>{desc}</span>
              </label>
            ))}
          </fieldset>
          <label className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/60 p-2.5 text-xs text-amber-900">
            <input type="checkbox" className="mt-0.5 accent-brand-500" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            <span>I confirm nothing else drove both the timing of these price cuts and demand (for example a holiday, an
              advert or a competitor&apos;s stock-out) beyond the variables ticked above. Without this, results are labelled
              predictive, not causal.</span>
          </label>
          {canRun && (
            <Button type="submit" className="w-full" disabled={running || !target.trim() || adj.length === 0}>
              <Play className="h-4 w-4" aria-hidden /> {running ? "Estimating…" : "Estimate effects"}
            </Button>
          )}
          {job && running && <p className="text-xs text-slate-500"><StatusBadge status={job.status} /> DoWhy and EconML run on the server; about 10–30 s.</p>}
        </form>
      )}
    </Card>
  );
}

function BenchForm({ canRun, running, job, onRun }: { canRun: boolean; running: boolean; job: Job | null;
  onRun: (b: { stores: number; weeks: number; seed: number; confounding: number }) => void }) {
  const [stores, setStores] = useState("40");
  const [weeks, setWeeks] = useState("52");
  const [seed, setSeed] = useState("7");
  const [conf, setConf] = useState("1");
  return (
    <Card title="Synthetic store panel" icon={FlaskConical}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault();
        onRun({ stores: Number(stores), weeks: Number(weeks), seed: Number(seed), confounding: Number(conf) }); }}>
        <p className="text-xs text-slate-500">True effects: promoted product +45 %, substitute −25 %, complement +30 %. Busy
          stores, peak season and weak previous weeks attract promotions, so the naive comparison is biased by design.</p>
        <div className="grid grid-cols-2 gap-2">
          <Field id="b-stores" label="Stores" type="number" min={5} max={200} value={stores} onChange={(e) => setStores(e.target.value)} />
          <Field id="b-weeks" label="Weeks" type="number" min={8} max={156} value={weeks} onChange={(e) => setWeeks(e.target.value)} />
          <Field id="b-seed" label="Seed" type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} />
          <Field id="b-conf" label="Confounding" type="number" min={0} max={3} step="0.5" value={conf} onChange={(e) => setConf(e.target.value)} />
        </div>
        {canRun && (
          <Button type="submit" className="w-full" disabled={running}>
            <Play className="h-4 w-4" aria-hidden /> {running ? "Running…" : "Run benchmark"}
          </Button>
        )}
        {job && running && <p className="text-xs text-slate-500"><StatusBadge status={job.status} /> About 30 s.</p>}
      </form>
    </Card>
  );
}

function HistoryList({ list, selectedId, onOpen }: { list: Intervention[] | null; selectedId?: string;
  onOpen: (id: string) => void }) {
  return (
    <Card title="Runs" icon={History}>
      {!list ? <Skeleton className="h-24" /> : list.length === 0 ? <p className="text-sm text-slate-500">No runs yet.</p> : (
        <ul className="-mx-2 max-h-[360px] space-y-1 overflow-y-auto">
          {list.map((i) => (
            <li key={i.id}>
              <button onClick={() => onOpen(i.id)} className={`w-full rounded-xl px-2.5 py-2 text-left transition-colors ${
                i.id === selectedId ? "bg-brand-50 ring-1 ring-brand-200" : "hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">{i.source === "synthetic_benchmark"
                    ? `Benchmark · seed ${String(i.params.seed)}` : i.target_sku}</span>
                  {i.label ? <Badge tone={LABEL[i.label].tone}>{LABEL[i.label].text}</Badge> : <StatusBadge status={i.status} />}
                </div>
                <p className="mt-0.5 text-xs text-slate-500">{fmtDate(i.created_at)}
                  {i.stale && <span className="text-amber-700"> · data changed</span>}</p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------- results ----------

function Header({ d, r, children }: { d: InterventionDetail; r: C3Result; children?: ReactNode }) {
  const l = LABEL[r.label];
  return (
    <section className="card relative overflow-hidden p-6 animate-rise">
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-200/40 blur-3xl" aria-hidden />
      <div className="relative flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={l.tone}>{l.text}</Badge>
            {d.stale && <Badge tone="amber">Data changed since this run</Badge>}
          </div>
          <p className="mt-2 max-w-xl text-sm text-slate-600">{d.source === "synthetic_benchmark"
            ? "Simulated panel: the causal structure is known by construction, so every estimate is scored against the true effect."
            : l.help}</p>
        </div>
        <p className="flex items-center gap-1 font-mono text-[11px] text-slate-400" title={d.content_hash ?? ""}>
          <Hash className="h-3 w-3" aria-hidden /> {d.content_hash?.slice(0, 16)}… · {r.engine_version} · {r.seconds}s
        </p>
      </div>
      <div className="relative">{children}</div>
    </section>
  );
}

const Metric = ({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) => (
  <div className="rounded-xl border border-line bg-white/80 px-3.5 py-2.5">
    <p className="text-xs text-slate-500">{label}</p>
    <p className={`mt-0.5 text-lg font-semibold tracking-tight tnum ${tone ?? "text-ink"}`}>{value}</p>
  </div>
);

function OrgView({ d, r }: { d: InterventionDetail; r: C3Result }) {
  const p = r.panel!;
  const roles = (Object.keys(r.roles ?? {}) as C3Role[]);
  return (
    <>
      <Header d={d} r={r}>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label="Promoted days" value={p.promoted_days} />
          <Metric label="Other days" value={p.other_days} />
          <Metric label="Discount depth" value={p.discount_depth === null ? "—" : `${(p.discount_depth * 100).toFixed(1)}%`} />
          <Metric label="Period" value={<span className="text-sm">{p.first_day} → {p.last_day}</span>} />
        </div>
        {r.reasons && r.reasons.length > 0 && (
          <ul className="mt-3 space-y-1 text-sm text-slate-600">
            {r.reasons.map((x, i) => <li key={i} className="flex gap-2"><span className="text-amber-500">•</span>{x}</li>)}
          </ul>
        )}
      </Header>
      {r.estimates.length > 0 && <Effects r={r} roles={roles} />}
      {r.impact && <Impact r={r} />}
      {p.series.length > 0 && <Series r={r} roles={roles} />}
      {r.checks && <Checks r={r} />}
      <Assumptions r={r} />
    </>
  );
}

/** Forest plot: each estimator's effect and 95 % interval, one panel per product role, own scale with a zero line. */
function Forest({ rows, truth, design }: { rows: C3Estimate[]; truth?: number | null; design?: number | null }) {
  const vals = rows.flatMap((e) => [e.ci_low, e.ci_high, e.ate]).filter((v): v is number => v !== null && Number.isFinite(v));
  if (truth !== undefined && truth !== null) vals.push(truth);
  if (design !== undefined && design !== null) vals.push(design);
  vals.push(0);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.08 || 1;
  const x = (v: number) => ((v - (lo - pad)) / (hi - lo + 2 * pad)) * 100;
  return (
    <div className="relative space-y-2 py-1">
      <div className="absolute inset-y-0 w-px bg-slate-300" style={{ left: `${x(0)}%` }} aria-hidden />
      {truth !== undefined && truth !== null && (
        <div className="absolute inset-y-0 w-0.5 bg-violet-500/70" style={{ left: `${x(truth)}%` }} title={`True effect ${truth.toFixed(2)}`} />
      )}
      {design !== undefined && design !== null && (
        <div className="absolute inset-y-0 border-l-2 border-dashed border-violet-400/70" style={{ left: `${x(design)}%` }}
          title={`Design parameter ${design.toFixed(2)}`} />
      )}
      {rows.map((e) => (
        <div key={e.estimator} className="relative h-5" title={`${EST_LABEL[e.estimator]}: ${n2(e.ate)} [${n2(e.ci_low)}, ${n2(e.ci_high)}]`}>
          {e.ci_low !== null && e.ci_high !== null && (
            <div className="absolute top-1/2 h-1 -translate-y-1/2 rounded-full opacity-60"
              style={{ left: `${x(e.ci_low)}%`, width: `${Math.max(0.5, x(e.ci_high) - x(e.ci_low))}%`, background: EST_COLOR[e.estimator] }} />
          )}
          {e.ate !== null && (
            <div className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-white"
              style={{ left: `${x(e.ate)}%`, background: EST_COLOR[e.estimator] }} />
          )}
        </div>
      ))}
    </div>
  );
}

function Effects({ r, roles }: { r: C3Result; roles: C3Role[] }) {
  return (
    <Card title="Effect per day of promotion" icon={Sigma} actions={
      <div className="flex flex-wrap gap-3 text-xs text-slate-500">
        {Object.entries(EST_LABEL).map(([k, l]) => (
          <span key={k} className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full" style={{ background: EST_COLOR[k] }} />{l}</span>
        ))}
      </div>
    }>
      <div className="space-y-5">
        {roles.map((role) => {
          const rows = r.estimates.filter((e) => e.role === role);
          const base = rows[0]?.baseline ?? null;
          const dPct = r.design_reference?.effect_pct?.[role];
          const design = dPct !== undefined && base !== null ? (dPct / 100) * base : null;
          return (
            <div key={role} className="grid gap-3 md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] md:items-center">
              <div>
                <p className="text-sm font-medium text-ink">
                  <span className="mr-1.5 inline-block h-2.5 w-2.5 rounded-full" style={{ background: ROLE_COLOR[role] }} />
                  {ROLE_LABEL[role]} · {r.roles?.[role]}
                </p>
                <p className="text-xs text-slate-500">Baseline {n2(base)} units/day on other days</p>
                <table className="mt-1.5 w-full whitespace-nowrap text-xs tnum">
                  <tbody>
                    {rows.map((e) => (
                      <tr key={e.estimator} className={e.estimator === r.impact?.estimator_used?.[role] ? "font-medium text-ink" : "text-slate-600"}>
                        <td className="py-0.5 pr-2">{EST_LABEL[e.estimator]}{e.estimator === r.impact?.estimator_used?.[role] && " ✓"}</td>
                        <td className="py-0.5 pr-2 text-right">{e.ate === null ? "failed" : `${e.ate >= 0 ? "+" : ""}${n2(e.ate)}`}</td>
                        <td className="py-0.5 pr-2 text-right text-slate-400">[{n2(e.ci_low)}, {n2(e.ci_high)}]</td>
                        <td className="py-0.5 text-right">{e.ate !== null && base ? `${e.ate >= 0 ? "+" : ""}${((e.ate / base) * 100).toFixed(0)}%` : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {dPct !== undefined && <p className="mt-1 text-[11px] text-violet-700">Generator design: {dPct > 0 ? "+" : ""}{dPct}% (dashed line)</p>}
              </div>
              <Forest rows={rows} design={design} />
            </div>
          );
        })}
      </div>
      <p className="mt-4 text-xs text-slate-500">
        ✓ marks the estimate used for impact, chosen by a fixed rule (Double ML with ≥ 500 days, otherwise backdoor
        regression). The naive difference ignores confounding and is shown only for comparison.
        {r.design_reference && <> {r.design_reference.caveat}</>}
      </p>
    </Card>
  );
}

function Impact({ r }: { r: C3Result }) {
  const im = r.impact!;
  const net = im.net_margin_change;
  return (
    <Card title={`Impact of a ${im.days}-day promotion at ${(im.discount * 100).toFixed(0)}% off`} icon={Scale}
      actions={<Badge tone={r.label === "CAUSAL_ESTIMATE" ? "green" : "amber"}>{r.label === "CAUSAL_ESTIMATE" ? "Causal" : "Predictive"} scenario</Badge>}>
      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Metric label="Net margin change (median)" value={fmtMoney(net.p50)} tone={net.p50 >= 0 ? "text-brand-700" : "text-red-600"} />
        <Metric label="5th percentile" value={fmtMoney(net.p05)} />
        <Metric label="95th percentile" value={fmtMoney(net.p95)} />
        <Metric label="Chance margin rises" value={`${(net.prob_positive * 100).toFixed(0)}%`} />
      </div>
      <Table head={["Product", "Role", "Effect/day", "Units needed", "On hand", "Stock", "Margin change (5–95%)"]}>
        {im.lines.map((l) => (
          <tr key={l.role}>
            <Td className="font-medium">{l.sku}</Td>
            <Td>{ROLE_LABEL[l.role]}</Td>
            <Td>{l.effect_per_day >= 0 ? "+" : ""}{l.effect_per_day.toFixed(2)}{l.effect_pct !== null && <span className="text-slate-400"> ({l.effect_pct > 0 ? "+" : ""}{l.effect_pct}%)</span>}</Td>
            <Td>{fmtNum(l.units_over_promotion)}</Td>
            <Td>{l.on_hand === null ? "—" : fmtNum(l.on_hand)}</Td>
            <Td>{l.stock_sufficient === null ? <Badge>unknown</Badge> : l.stock_sufficient ? <Badge tone="green">covers</Badge> : <Badge tone="red">short</Badge>}</Td>
            <Td>{fmtMoney(l.margin_change.p50)} <span className="text-xs text-slate-400">({fmtMoney(l.margin_change.p05)} – {fmtMoney(l.margin_change.p95)})</span></Td>
          </tr>
        ))}
      </Table>
      <p className="mt-2 text-xs text-slate-500">{im.method} Margins use unit costs from the product master{r.is_synthetic ? "" : "; on public datasets those costs are assumed"}.</p>
    </Card>
  );
}

function Series({ r, roles }: { r: C3Result; roles: C3Role[] }) {
  const s = r.panel!.series;
  const option = useMemo<EChartsOption>(() => {
    const areas: [{ xAxis: string }, { xAxis: string }][] = [];
    let start: string | null = null;
    s.forEach((p, i) => {
      if (p.promo && start === null) start = p.day;
      if ((!p.promo || i === s.length - 1) && start !== null) {
        areas.push([{ xAxis: start }, { xAxis: p.promo ? p.day : s[i - 1].day }]);
        start = null;
      }
    });
    return {
      grid: { left: 40, right: 12, top: 30, bottom: 28 },
      tooltip: { trigger: "axis" },
      legend: { top: 0, data: roles.map((x) => ROLE_LABEL[x]) },
      xAxis: { type: "category", data: s.map((p) => p.day), axisLabel: { color: CHART.axis }, axisLine: { lineStyle: { color: CHART.grid } } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: CHART.grid } }, axisLabel: { color: CHART.axis } },
      series: roles.map((role, k) => ({
        name: ROLE_LABEL[role], type: "line", symbol: "none", data: s.map((p) => p[role] ?? 0),
        lineStyle: { width: 1.6, color: ROLE_COLOR[role] }, itemStyle: { color: ROLE_COLOR[role] },
        ...(k === 0 ? { markArea: { silent: true, itemStyle: { color: "rgba(126,226,184,0.18)" }, data: areas } } : {}),
      })),
    } as EChartsOption;
  }, [s, roles]);
  return (
    <Card title="Daily units (shaded: promoted days)" icon={LineChart}>
      <EChart option={option} height={260} ariaLabel="Daily units of the promoted, substitute and complement products" />
    </Card>
  );
}

function Checks({ r }: { r: C3Result }) {
  const refs = r.estimates.find((e) => e.role === "target" && e.estimator === "backdoor")?.refutations ?? [];
  return (
    <Card title="Checks and refutation tests" icon={ShieldCheck}>
      <ul className="space-y-2">
        {r.checks!.map((c) => (
          <li key={c.check} className="flex items-start gap-2 text-sm">
            {c.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-label="passed" />
              : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" aria-label="not passed" />}
            <span><span className="font-medium text-ink">{c.check.replaceAll("_", " ")}</span> — <span className="text-slate-600">{c.detail}</span></span>
          </li>
        ))}
      </ul>
      {refs.length > 0 && <RefTable refs={refs} />}
    </Card>
  );
}

function RefTable({ refs }: { refs: C3Estimate["refutations"] }) {
  return (
    <div className="mt-4">
      <Table head={["Refutation (target, backdoor)", "Original", "New effect", "p-value", "Result"]}>
        {refs.map((x) => (
          <tr key={x.test}>
            <Td className="whitespace-normal"><span className="font-medium">{x.test.replaceAll("_", " ")}</span><br />
              <span className="text-xs text-slate-500">{x.error ?? x.meaning}</span></Td>
            <Td>{n2(x.original)}</Td><Td>{n2(x.new_effect)}</Td><Td>{x.p_value == null ? "—" : x.p_value.toFixed(3)}</Td>
            <Td>{x.passed === null ? <Badge>error</Badge> : x.passed ? <Badge tone="green">passed</Badge> : <Badge tone="red">failed</Badge>}</Td>
          </tr>
        ))}
      </Table>
    </div>
  );
}

function Assumptions({ r }: { r: C3Result }) {
  return (
    <Card title="Causal model and assumptions" icon={GitBranch}>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <p className="mb-1 text-sm font-medium text-ink">Adjustment set</p>
          <div className="flex flex-wrap gap-1.5">{r.adjustment_set.length ? r.adjustment_set.map((c) => <Badge key={c}>{c}</Badge>)
            : <span className="text-sm text-slate-500">none</span>}</div>
          <p className="mb-1 mt-3 text-sm font-medium text-ink">Graph edges ({r.dag.length})</p>
          <p className="font-mono text-[11px] leading-5 text-slate-500">{r.dag.map(([a, b]) => `${a}→${b}`).join("  ")}</p>
        </div>
        <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
      </div>
    </Card>
  );
}

function BenchmarkView({ d, r }: { d: InterventionDetail; r: C3Result }) {
  const roles: C3Role[] = ["target", "substitute", "complement"];
  const mape = r.mean_abs_pct_error ?? {};
  return (
    <>
      <Header d={d} r={r}>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Metric label="Store-weeks" value={(r.scm!.stores * r.scm!.weeks).toLocaleString()} />
          <Metric label="Promoted share" value={`${(r.scm!.promoted_share * 100).toFixed(1)}%`} />
          {(["naive", "dml"] as const).map((k) => (
            <Metric key={k} label={`${EST_LABEL[k]} mean error`} value={mape[k] === undefined ? "—" : `${mape[k].toFixed(1)}%`}
              tone={k === "naive" ? "text-red-600" : "text-brand-700"} />
          ))}
        </div>
      </Header>
      <Card title="Estimates against the known truth" icon={Sigma} actions={
        <span className="inline-flex items-center gap-1 text-xs text-slate-500"><span className="h-3 w-0.5 bg-violet-500" /> true effect</span>}>
        <div className="space-y-5">
          {roles.map((role) => {
            const rows = r.estimates.filter((e) => e.role === role);
            const t = r.truth![role];
            return (
              <div key={role} className="grid gap-3 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:items-center">
                <div>
                  <p className="text-sm font-medium text-ink">{ROLE_LABEL[role]} · true effect {t.ate_units >= 0 ? "+" : ""}{t.ate_units.toFixed(2)} units ({t.ate_pct.toFixed(1)}%)</p>
                  <table className="mt-1.5 w-full whitespace-nowrap text-xs tnum">
                    <tbody>
                      {rows.map((e) => (
                        <tr key={e.estimator} className="text-slate-600">
                          <td className="py-0.5 pr-2">{EST_LABEL[e.estimator]}</td>
                          <td className="py-0.5 pr-2 text-right">{n2(e.ate)}</td>
                          <td className="py-0.5 pr-2 text-right text-slate-400">[{n2(e.ci_low)}, {n2(e.ci_high)}]</td>
                          <td className={`py-0.5 pr-2 text-right ${(e.abs_pct_error ?? 0) > 15 ? "text-red-600" : "text-brand-700"}`}>
                            {e.abs_pct_error == null ? "—" : `${e.abs_pct_error.toFixed(1)}% off`}</td>
                          <td className="py-0.5 text-right">{e.covers_truth == null ? "" : e.covers_truth ? "covers" : "misses"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Forest rows={rows} truth={t.ate_units} />
              </div>
            );
          })}
        </div>
        <p className="mt-4 text-xs text-slate-500">“Covers” means the 95 % interval contains the true effect. The backdoor
          regression assumes a constant, additive effect while the true effects are multiplicative, so some bias remains.</p>
      </Card>
      {(() => {
        const refs = r.estimates.find((e) => e.role === "target" && e.estimator === "backdoor")?.refutations ?? [];
        return refs.length ? <Card title="Refutation tests" icon={ShieldCheck}><RefTable refs={refs} /></Card> : null;
      })()}
      <Assumptions r={r} />
      {r.estimates.some((e) => e.ate === null) && (
        <Alert kind="warning"><CircleSlash className="mr-1 inline h-4 w-4" />Some estimators failed; see their notes.</Alert>
      )}
    </>
  );
}
