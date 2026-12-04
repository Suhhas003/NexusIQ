"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusBadge, fmtDate } from "@/components/data";
import { Play } from "lucide-react";
import { Accent } from "@/components/brand";
import { Alert, Badge, Button, PageHeader, Skeleton } from "@/components/ui";
import { ApiError, errorMessage, type Job, type RunDetail } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";
import { CaseTab, LedgerTab, ProcessTab, ReconciliationTab, RollforwardTab, PartnersTab } from "./tabs";

const TABS = [
  ["recon", "Reconciliation"],
  ["ledger", "Ledger"],
  ["rollforward", "Stock & cash"],
  ["process", "Processes"],
  ["partners", "Suppliers & customers"],
  ["case", "Case lookup"],
] as const;
type Tab = (typeof TABS)[number][0];

export default function ExplorerPage() {
  const { api, can } = useAuth();
  const [run, setRun] = useState<RunDetail | null>(null);
  const [none, setNone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [tab, setTab] = useState<Tab>("recon");
  const canRun = can("finance:reconcile");

  const load = useCallback(async () => {
    try {
      setRun(await api.latestRun());
      setNone(false);
    } catch (e) {
      if (e instanceof ApiError && e.code === "no_reconciliation") setNone(true);
      else setError(errorMessage(e));
    }
  }, [api]);
  useEffect(() => { load(); }, [load]);

  async function reconcile() {
    setError(null);
    try {
      const done = await waitForJob(api.job, await api.startReconciliation(), setJob);
      if (done.status === "failed") setError(`Reconciliation failed: ${done.error}`);
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const running = job !== null && (job.status === "queued" || job.status === "running");

  return (
    <div className="max-w-7xl space-y-5">
      <PageHeader
        eyebrow={<Badge tone="brand">C1</Badge>}
        title={<>Process &amp; finance <Accent>explorer</Accent></>}
        subtitle="Every committed purchase, receipt, shipment, invoice and payment posted to a balanced double-entry ledger by fixed rules, then reconciled against stock counts, cash and matching documents. Discrepancies are reported, never auto-corrected."
        actions={<>
          {job && <StatusBadge status={job.status} />}
          <Button onClick={reconcile} disabled={!canRun || running}>
            <Play className="h-4 w-4" aria-hidden />
            {running ? "Reconciling…" : run ? "Re-run reconciliation" : "Run reconciliation"}
          </Button>
        </>}
      />

      {error && <Alert>{error}</Alert>}
      {!canRun && <Alert kind="info">Your role can view reconciled results but not start a reconciliation run.</Alert>}
      {none && !run && (
        <Alert kind="info">
          No reconciliation has been run yet. Commit data in the{" "}
          <Link className="underline" href="/app/data-hub">Business Data Hub</Link>, then run reconciliation.
        </Alert>
      )}
      {!run && !none && !error && <Skeleton className="h-64" />}

      {run && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span>Run {fmtDate(run.finished_at)}</span>
            <span>· period {run.period_start} to {run.period_end} (exclusive)</span>
            <span>· {run.source_version_count} dataset versions</span>
            <code className="text-xs" title="Fingerprint of the committed dataset versions used">{run.data_fingerprint.slice(0, 12)}…</code>
            {run.is_synthetic && <Badge tone="violet">Synthetic data</Badge>}
            {run.summary.trial_balance.balanced ? <Badge tone="green">Ledger balanced</Badge> : <Badge tone="red">Ledger NOT balanced</Badge>}
          </div>
          {run.stale && (
            <Alert kind="warning">
              Committed data has changed since this run. Figures below describe the earlier data; re-run reconciliation
              to refresh them.
            </Alert>
          )}

          <nav className="inline-flex flex-wrap gap-1 rounded-2xl border border-line bg-white p-1 shadow-sm" aria-label="Explorer sections">
            {TABS.map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)} aria-current={tab === k ? "page" : undefined}
                className={`rounded-xl px-3.5 py-1.5 text-sm transition-colors ${tab === k ? "bg-brand-50 font-medium text-brand-800 ring-1 ring-brand-200" : "text-slate-600 hover:bg-slate-50 hover:text-ink"}`}>
                {label}
              </button>
            ))}
          </nav>

          {tab === "recon" && <ReconciliationTab run={run} />}
          {tab === "ledger" && <LedgerTab run={run} />}
          {tab === "rollforward" && <RollforwardTab run={run} />}
          {tab === "process" && <ProcessTab onOpenCase={() => setTab("case")} />}
          {tab === "partners" && <PartnersTab run={run} />}
          {tab === "case" && <CaseTab />}
        </>
      )}
    </div>
  );
}
