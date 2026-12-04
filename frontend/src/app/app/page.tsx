"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  Activity, AlertTriangle, ArrowRight, BarChart3, CalendarDays, CheckCircle2, Coins, IndianRupee, Percent,
  ShieldCheck, Wallet, Workflow,
} from "lucide-react";
import { CHART, EChart, fmtMoney, mintFill, Sparkline } from "@/components/chart";
import { SyntheticBadge } from "@/components/data";
import { Alert, Badge, Card, Delta, PageHeader, Skeleton } from "@/components/ui";
import { errorMessage, type AuditLog, type OverviewKpis, type ReconException } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const PIPELINE = [
  { c: "C1", title: "Reconciled process graph", phase: 3, href: "/app/explorer" },
  { c: "C2", title: "Evidence and VOI", phase: 4, href: "/app/evidence" },
  { c: "C3", title: "Causal spillover", phase: 5, href: "/app/interventions" },
  { c: "C4", title: "Liquidity-safe planner", phase: 6, href: "/app/planner" },
  { c: "C5", title: "Decision provenance", phase: 7, href: "/app/decisions" },
];

// Milestone the codebase has completed. Updated with each milestone report (docs/PROGRESS.md).
const COMPLETED_PHASE = 8;

const fmtDay = (iso?: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

const ACTIVITY: Record<string, string> = {
  "reconciliation.run": "Reconciliation run completed", "dataset.upload": "Dataset uploaded",
  "dataset.mapping_change": "Column mapping changed", "dataset.commit": "Dataset version committed",
  "demo.reset_synthetic": "Synthetic demo reset", "decision_request.created": "Decision request created",
  "evidence.evaluated": "Evidence evaluated", "evidence.submitted": "Missing evidence supplied",
  "org.create": "Organization created", "org.update": "Organization updated", "org.member_add": "Member added",
  "org.member_remove": "Member removed", "org.member_role_change": "Member role changed",
  "auth.login": "Signed in", "auth.register": "Account registered",
};

function activityDetail(a: AuditLog): string {
  const d = a.details as Record<string, unknown>;
  if (a.action === "reconciliation.run") {
    const e = d.exceptions as Record<string, number> | undefined;
    return `${d.entries ?? "?"} journal entries · ${e?.error ?? 0} errors, ${e?.warning ?? 0} warnings`;
  }
  if (a.action === "evidence.evaluated") return `${String(d.readiness ?? "").toLowerCase()} → ${String(d.action ?? "").replaceAll("_", " ").toLowerCase()}`;
  if (a.action === "decision_request.created") return `${String(d.decision_type ?? "").replaceAll("_", " ")} · ${d.sku ?? ""}`;
  if (a.action === "evidence.submitted") return `${String(d.item_key ?? "").replaceAll("_", " ")} = ${d.value}`;
  return a.target_type ? `${a.target_type.replaceAll("_", " ")}` : "";
}

export default function OverviewPage() {
  const { api, currentOrg, can } = useAuth();
  const [kpi, setKpi] = useState<OverviewKpis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [anomalies, setAnomalies] = useState<ReconException[] | null>(null);
  const [activity, setActivity] = useState<AuditLog[] | null>(null);
  const [series, setSeries] = useState<"revenue" | "gross" | "cash">("revenue");
  const canFinance = can("finance:read");
  const canAudit = can("audit:read");

  useEffect(() => {
    if (!canFinance) return;
    api.overviewKpis().then((k) => {
      setKpi(k);
      if (k.available && k.run_id) {
        Promise.all([api.runExceptions(k.run_id, { severity: "error", limit: 5 }),
                     api.runExceptions(k.run_id, { severity: "warning", limit: 5 })])
          .then(([e, w]) => setAnomalies([...e.items, ...w.items].slice(0, 5))).catch(() => setAnomalies([]));
      }
    }).catch((e) => setError(errorMessage(e)));
    if (canAudit) api.auditLogs(6).then((p) => setActivity(p.items)).catch(() => setActivity([]));
  }, [api, canFinance, canAudit]);

  const w = kpi?.weekly ?? [];
  const rev = w.map((x) => Number(x.revenue));
  const gp = w.map((x) => Number(x.revenue) - Number(x.cogs));
  const cash = w.map((x) => Number(x.closing_cash));

  const main = useMemo<EChartsOption | null>(() => {
    if (!w.length) return null;
    const data = series === "revenue" ? rev : series === "gross" ? gp : cash;
    const name = series === "revenue" ? "Revenue" : series === "gross" ? "Gross profit" : "Closing cash";
    return {
      grid: { left: 64, right: 16, top: 16, bottom: 28 },
      tooltip: { trigger: "axis", valueFormatter: (v) => fmtMoney(v as number) },
      xAxis: { type: "category", data: w.map((x) => fmtDay(x.start).replace(/ \d{4}$/, "")), boundaryGap: false,
               axisLine: { lineStyle: { color: CHART.grid } }, axisTick: { show: false }, axisLabel: { color: CHART.axis } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: CHART.grid } }, axisLabel: {
        color: CHART.axis, formatter: (v: number) => (Math.abs(v) >= 1e5 ? `${(v / 1e5).toFixed(1)} L` : `${Math.round(v / 1000)}k`) } },
      series: [{ name, type: "line", smooth: true, symbol: "circle", symbolSize: 6, showSymbol: false, data,
                 lineStyle: { width: 2.5, color: CHART.mint }, itemStyle: { color: CHART.mint }, areaStyle: { color: mintFill() } }],
      animationDuration: 900,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kpi, series]);

  const pm = kpi?.purchase_match;
  const donut = useMemo<EChartsOption | null>(() => {
    if (!pm?.total) return null;
    return {
      tooltip: { trigger: "item" },
      series: [{
        type: "pie", radius: ["68%", "86%"], avoidLabelOverlap: false, label: { show: false }, padAngle: 2,
        itemStyle: { borderRadius: 6 },
        data: [
          { name: "Matched", value: pm.matched, itemStyle: { color: CHART.mint } },
          { name: "In progress", value: pm.in_progress, itemStyle: { color: CHART.mintSoft } },
          { name: "Mismatched", value: pm.mismatched, itemStyle: { color: CHART.amber } },
        ],
      }],
      graphic: [
        { type: "text", left: "center", top: "40%", style: { text: `${pm.matched_pct ?? 0}%`, fontSize: 26, fontWeight: 600, fill: CHART.ink } },
        { type: "text", left: "center", top: "56%", style: { text: "matched", fontSize: 12, fill: "#64748b" } },
      ],
    };
  }, [pm]);

  const k = kpi?.kpis;
  const t = kpi?.trend;
  const errors = kpi?.exceptions?.error ?? 0;
  const warnings = kpi?.exceptions?.warning ?? 0;

  return (
    <div className="mx-auto max-w-[1280px] space-y-6">
      <PageHeader
        title="Dashboard"
        subtitle={<>A reconciled view of {currentOrg?.organization_name}&apos;s operations.</>}
        eyebrow={kpi?.available ? <>
          <SyntheticBadge synthetic={!!kpi.is_synthetic} />
          {kpi.ledger_balanced ? <Badge tone="green"><CheckCircle2 className="h-3 w-3" />Ledger balanced</Badge>
            : <Badge tone="red">Ledger not balanced</Badge>}
        </> : undefined}
        actions={kpi?.available ? (
          <span className="card inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm text-ink" title="Reconciled period (end exclusive)">
            <CalendarDays className="h-4 w-4 text-slate-500" />{fmtDay(kpi.period_start)} – {fmtDay(kpi.period_end)}
          </span>
        ) : undefined}
      />

      {!canFinance && <Alert kind="info">Your role cannot view financial figures.</Alert>}
      {error && <Alert>{error}</Alert>}
      {kpi?.stale && <Alert kind="warning">Data changed after the last reconciliation. Re-run it in the <Link className="underline" href="/app/explorer">Explorer</Link> to refresh these figures.</Alert>}
      {kpi && !kpi.available && (
        <Card>
          <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-base font-semibold text-ink">Start with your data</p>
              <p className="text-sm text-slate-500">Commit P2P/O2C records in the Data Hub, then reconcile them to see figures here.</p>
            </div>
            <Link href="/app/data-hub" className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-b from-brand-300 to-brand-400 px-4 py-2 text-sm font-medium text-brand-950">
              Open Data Hub <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </Card>
      )}

      {canFinance && !kpi && !error && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-36" />)}</div>
      )}

      {kpi?.available && k && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Kpi icon={IndianRupee} label="Revenue" value={fmtMoney(k.revenue)} delta={t?.revenue_pct} spark={rev}
                 hint={t ? `Week ${t.week} vs week ${t.previous_week}` : undefined} />
            <Kpi icon={Percent} label="Gross margin" value={`${k.gross_margin_pct ?? "—"}%`} delta={t?.gross_profit_pct}
                 spark={gp} hint={t ? `Gross profit, week ${t.week} vs ${t.previous_week}` : undefined}
                 sub={`Gross profit ${fmtMoney(k.gross_profit)}`} />
            <Kpi icon={Wallet} label="Closing cash" value={fmtMoney(k.cash)} delta={t?.closing_cash_pct} spark={cash}
                 hint={t ? `Week ${t.week} vs week ${t.previous_week}` : undefined} />
            <Kpi icon={AlertTriangle} label="Open errors" value={String(errors)} tone={errors ? "red" : "green"}
                 sub={`${warnings} warnings · ${kpi.exceptions?.info ?? 0} info`} />
          </div>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
            <Card title="Weekly performance" icon={BarChart3} actions={
              <div role="tablist" aria-label="Series" className="flex rounded-xl border border-line bg-slate-50 p-0.5 text-sm">
                {([["revenue", "Revenue"], ["gross", "Gross profit"], ["cash", "Cash"]] as const).map(([key, label]) => (
                  <button key={key} role="tab" aria-selected={series === key} onClick={() => setSeries(key)}
                          className={`rounded-[10px] px-3 py-1 transition-all ${series === key ? "bg-white font-medium text-ink shadow-sm" : "text-slate-500 hover:text-ink"}`}>
                    {label}
                  </button>
                ))}
              </div>
            }>
              {main && <EChart option={main} height={280} ariaLabel="Weekly revenue, gross profit or closing cash" />}
            </Card>
            <Card title="Purchase order matching" icon={Workflow}>
              {donut && pm && (
                <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-center gap-2">
                  <EChart option={donut} height={210} ariaLabel={`${pm.matched_pct}% of purchase orders three-way matched`} />
                  <ul className="space-y-3 text-sm">
                    {[["Matched", pm.matched, CHART.mint], ["In progress", pm.in_progress, CHART.mintSoft],
                      ["Mismatched", pm.mismatched, CHART.amber]].map(([l, v, c]) => (
                      <li key={l as string} className="flex items-center justify-between gap-2">
                        <span className="flex items-center gap-2 text-slate-600"><span className="h-2.5 w-2.5 rounded-full" style={{ background: c as string }} />{l}</span>
                        <span className="font-semibold text-ink tnum">{v as number}</span>
                      </li>
                    ))}
                    <li className="border-t border-line pt-2 text-xs text-slate-500">{pm.total} POs · three-way match (PO, receipt, invoice)</li>
                  </ul>
                </div>
              )}
            </Card>
          </div>

          <div className={`grid gap-4 ${canAudit ? "xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]" : ""}`}>
            <Card title="Open anomalies" icon={AlertTriangle} actions={
              <Link href="/app/explorer" className="inline-flex items-center gap-1 text-sm font-medium text-brand-700 hover:underline">View all <ArrowRight className="h-4 w-4" /></Link>
            }>
              {!anomalies ? <Skeleton className="h-40" /> : anomalies.length === 0 ? (
                <p className="text-sm text-slate-500">No errors or warnings in the latest run.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm tnum">
                    <thead><tr className="border-b border-line text-left text-xs uppercase tracking-wide text-slate-500">
                      <th className="py-2 pr-3 font-medium">Object</th><th className="py-2 pr-3 font-medium">Check</th>
                      <th className="py-2 pr-3 font-medium">Description</th><th className="py-2 pr-3 text-right font-medium">Amount</th>
                      <th className="py-2 pr-3 font-medium">Severity</th><th className="sr-only">Open</th></tr></thead>
                    <tbody>
                      {anomalies.map((a) => (
                        <tr key={a.id} className="border-b border-slate-100 last:border-0 hover:bg-brand-50/40">
                          <td className="whitespace-nowrap py-2.5 pr-3 font-medium text-ink">{a.object_key}</td>
                          <td className="py-2.5 pr-3 capitalize text-slate-600">{a.check.replaceAll("_", " ")}</td>
                          <td className="max-w-[220px] truncate py-2.5 pr-3 text-slate-600" title={a.message}>{a.message}</td>
                          <td className="py-2.5 pr-3 text-right">{a.amount ? fmtMoney(a.amount) : "—"}</td>
                          <td className="py-2.5 pr-3"><Badge tone={a.severity === "error" ? "red" : "amber"}>{a.severity === "error" ? "High" : "Medium"}</Badge></td>
                          <td className="py-2.5"><Link href="/app/explorer" aria-label={`Open ${a.object_key}`} className="text-slate-400 hover:text-brand-700"><ArrowRight className="h-4 w-4" /></Link></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
            {canAudit && (
              <Card title="Recent activity" icon={Activity}>
                {!activity ? <Skeleton className="h-40" /> : activity.length === 0 ? <p className="text-sm text-slate-500">No activity yet.</p> : (
                  <ol className="relative space-y-4 before:absolute before:bottom-2 before:left-[5px] before:top-2 before:w-px before:bg-line">
                    {activity.map((a, i) => (
                      <li key={a.id} className="relative flex gap-3 pl-6">
                        <span className={`absolute left-0 top-1.5 h-[11px] w-[11px] rounded-full ring-4 ring-white ${i === 0 ? "bg-brand-500" : "border border-slate-300 bg-white"}`} />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-ink">{ACTIVITY[a.action] ?? a.action}</p>
                          <p className="truncate text-xs text-slate-500">{activityDetail(a)}</p>
                        </div>
                        <span className="shrink-0 text-xs text-slate-400">{ago(a.created_at)}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </Card>
            )}
          </div>
        </>
      )}

      <Card title="Decision pipeline" icon={ShieldCheck}>
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {PIPELINE.map((p) => {
            const live = p.phase <= COMPLETED_PHASE;
            return (
              <li key={p.c}>
                <Link href={p.href} className={`group block h-full rounded-2xl border p-4 transition-all ${live ? "border-brand-100 bg-brand-50/40 hover:-translate-y-0.5 hover:shadow-md" : "border-line bg-white"}`}>
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-brand-700">{p.c}</span>
                    {live ? <Badge tone="green">Live</Badge> : <Badge>Milestone {p.phase}</Badge>}
                  </div>
                  <p className="mt-2 text-sm font-medium text-ink">{p.title}</p>
                </Link>
              </li>
            );
          })}
        </ol>
      </Card>
      <p className="flex items-center gap-1.5 text-xs text-slate-500">
        <Coins className="h-3.5 w-3.5" />
        Every figure is a balance of the reconciled double-entry ledger computed by the backend (descriptive, not a forecast).
        Change chips compare the last two complete weeks of the period.
      </p>
    </div>
  );
}

function Kpi({ icon: Icon, label, value, delta, spark, hint, sub, tone }: {
  icon: typeof Wallet; label: string; value: string; delta?: number | null; spark?: number[]; hint?: string;
  sub?: string; tone?: "red" | "green";
}) {
  const iconTone = tone === "red" ? "bg-red-50 text-red-500" : "bg-brand-50 text-brand-600";
  return (
    <div className="card relative overflow-hidden p-5 animate-rise transition-shadow hover:shadow-lg">
      <div className="flex items-start justify-between">
        <span className={`flex h-10 w-10 items-center justify-center rounded-xl ${iconTone}`}><Icon className="h-5 w-5" /></span>
        <Delta pct={delta} label={hint} />
      </div>
      <p className={`mt-4 text-[26px] font-semibold leading-none tracking-tight tnum ${tone === "red" ? "text-red-600" : "text-ink"}`}>{value}</p>
      <p className="mt-1.5 text-sm text-slate-500">{label}</p>
      {sub && <p className="mt-0.5 text-xs text-slate-400">{sub}</p>}
      {spark && spark.length > 1 && <div className="-mx-5 -mb-5 mt-3"><Sparkline values={spark} /></div>}
    </div>
  );
}
