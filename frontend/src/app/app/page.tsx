"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { EChart, fmtMoney } from "@/components/chart";
import { Stat } from "@/components/data";
import { Alert, Badge, Card, Spinner } from "@/components/ui";
import { errorMessage, type Health, type OverviewKpis } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { NAV } from "@/lib/nav";

const PIPELINE = [
  { c: "C1", title: "Financially reconciled process graph", phase: 3 },
  { c: "C2", title: "Decision-specific evidence & VOI", phase: 4 },
  { c: "C3", title: "Causal spillover-aware interventions", phase: 5 },
  { c: "C4", title: "Liquidity-constrained robust planner", phase: 6 },
  { c: "C5", title: "Decision provenance & verification", phase: 7 },
];

// Milestone the codebase has completed. Updated with each milestone report (docs/PROGRESS.md).
const COMPLETED_PHASE = 3;

export default function OverviewPage() {
  const { api, currentOrg, can } = useAuth();
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [kpi, setKpi] = useState<OverviewKpis | null>(null);
  const [kpiError, setKpiError] = useState<string | null>(null);
  const canFinance = can("finance:read");

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(errorMessage(e)));
    if (canFinance) api.overviewKpis().then(setKpi).catch((e) => setKpiError(errorMessage(e)));
  }, [api, canFinance]);

  const weekly = useMemo<EChartsOption | null>(() => {
    const w = kpi?.weekly;
    if (!w?.length) return null;
    return {
      grid: { left: 70, right: 70, top: 40, bottom: 30 },
      tooltip: { trigger: "axis" },
      legend: { top: 0 },
      xAxis: { type: "category", data: w.map((x) => `W${x.week}`) },
      yAxis: [{ type: "value", name: "per week" }, { type: "value", name: "cash", splitLine: { show: false } }],
      series: [
        { name: "Revenue", type: "bar", data: w.map((x) => Number(x.revenue)) },
        { name: "COGS", type: "bar", data: w.map((x) => Number(x.cogs)) },
        { name: "Closing cash", type: "line", yAxisIndex: 1, data: w.map((x) => Number(x.closing_cash)) },
      ],
    };
  }, [kpi]);

  return (
    <div className="max-w-5xl space-y-6">
      <header>
        <p className="text-sm text-slate-500">Executive Overview</p>
        <h1 className="text-2xl font-semibold text-ink">{currentOrg?.organization_name}</h1>
      </header>

      {!canFinance && <Alert kind="info">Your role cannot view financial figures.</Alert>}
      {kpiError && <Alert>{kpiError}</Alert>}
      {canFinance && !kpi && !kpiError && <Spinner />}
      {kpi && !kpi.available && (
        <Alert kind="info">
          No figures yet. KPIs appear here once data is committed in the{" "}
          <Link className="underline" href="/app/data-hub">Business Data Hub</Link> and reconciled in the{" "}
          <Link className="underline" href="/app/explorer">Process &amp; Finance Explorer</Link>.
        </Alert>
      )}
      {kpi?.available && kpi.kpis && (
        <Card title="Reconciled position" actions={
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
            {kpi.is_synthetic && <Badge tone="amber">Synthetic data</Badge>}
            {kpi.ledger_balanced ? <Badge tone="green">Ledger balanced</Badge> : <Badge tone="red">Ledger NOT balanced</Badge>}
            <span>Period {kpi.period_start} to {kpi.period_end} (exclusive)</span>
          </div>
        }>
          {kpi.stale && (
            <div className="mb-3"><Alert kind="warning">Data changed after the last reconciliation; re-run it in the Explorer to refresh these figures.</Alert></div>
          )}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Revenue" value={fmtMoney(kpi.kpis.revenue)} />
            <Stat label={`Gross profit (${kpi.kpis.gross_margin_pct ?? "—"}%)`} value={fmtMoney(kpi.kpis.gross_profit)} />
            <Stat label="Cash" value={fmtMoney(kpi.kpis.cash)} />
            <Stat label="Working capital" value={fmtMoney(kpi.kpis.working_capital)} />
            <Stat label="Receivables" value={fmtMoney(kpi.kpis.receivables)} />
            <Stat label="Inventory (standard cost)" value={fmtMoney(kpi.kpis.inventory_value)} />
            <Stat label="Payables" value={fmtMoney(kpi.kpis.payables)} />
            <Stat label="Reconciliation exceptions" tone={kpi.exceptions?.error ? "red" : undefined}
              value={`${kpi.exceptions?.error ?? 0} errors · ${kpi.exceptions?.warning ?? 0} warnings`} />
          </div>
          {weekly && <div className="mt-4"><EChart option={weekly} ariaLabel="Weekly revenue, COGS and closing cash" /></div>}
          <p className="mt-2 text-xs text-slate-500">
            All figures are balances of the reconciled double-entry ledger computed by the backend (descriptive, not
            forecasts). {kpi.kpis.definitions.working_capital}.{" "}
            <Link className="text-brand-700 underline" href="/app/explorer">Open the Explorer</Link> for the ledger,
            roll-forwards and exceptions.
          </p>
        </Card>
      )}

      <Card title="Decision-orchestration pipeline">
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {PIPELINE.map((p) => (
            <li key={p.c} className="rounded-md border border-slate-200 p-3">
              <p className="text-xs font-semibold text-brand-700">{p.c}</p>
              <p className="mt-1 text-sm font-medium text-ink">{p.title}</p>
              <div className="mt-2">
                {p.phase <= COMPLETED_PHASE ? <Badge tone="brand">Available</Badge> : <Badge tone="amber">Phase {p.phase}</Badge>}
              </div>
            </li>
          ))}
        </ol>
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card title="System status">
          {error && <Alert>{error}</Alert>}
          {!error && !health && <Spinner />}
          {health && (
            <dl className="grid grid-cols-2 gap-y-2 text-sm">
              <dt className="text-slate-500">API</dt>
              <dd className={health.status === "ok" ? "text-emerald-700" : "text-red-700"}>{health.status}</dd>
              <dt className="text-slate-500">Database</dt>
              <dd>{health.database.dialect} {health.database.ok ? "· connected" : "· unavailable"}</dd>
              <dt className="text-slate-500">Version</dt>
              <dd>{health.version} ({health.environment})</dd>
            </dl>
          )}
        </Card>
        <Card title="Your access">
          <p className="text-sm text-slate-700">Role: <strong>{currentOrg?.role.replace("_", " ")}</strong></p>
          <p className="mt-2 text-xs text-slate-500">{currentOrg?.permissions.join(" · ")}</p>
        </Card>
      </div>

      <Card title="Screens">
        <ul className="grid gap-2 sm:grid-cols-2">
          {NAV.filter((n) => n.slug).map((n) => (
            <li key={n.slug} className="flex items-center justify-between text-sm">
              <Link href={`/app/${n.slug}`} className="text-brand-700 hover:underline">{n.label}</Link>
              {n.phase <= COMPLETED_PHASE ? <Badge tone="brand">Available</Badge> : <Badge>Phase {n.phase}</Badge>}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
