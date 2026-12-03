"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Alert, Badge, Card, Spinner } from "@/components/ui";
import { errorMessage, type Health } from "@/lib/api";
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
const COMPLETED_PHASE = 1;

export default function OverviewPage() {
  const { api, currentOrg } = useAuth();
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(errorMessage(e)));
  }, [api]);

  return (
    <div className="max-w-5xl space-y-6">
      <header>
        <p className="text-sm text-slate-500">Executive Overview</p>
        <h1 className="text-2xl font-semibold text-ink">{currentOrg?.organization_name}</h1>
      </header>

      <Alert kind="info">
        Business KPIs (revenue, contribution profit, working capital, cash) appear here once datasets are imported and
        reconciled (Phases 2–3). No figures are shown until they come from reconciled backend data.
      </Alert>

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
