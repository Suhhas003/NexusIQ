"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { StatusBadge, fmtDate } from "@/components/data";
import { Alert, Badge, Button, Spinner } from "@/components/ui";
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
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-ink">Process &amp; Finance Explorer</h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-600">
            Contribution 1: every committed purchase, receipt, shipment, invoice and payment is posted to a balanced
            double-entry ledger by fixed rules, then reconciled against stock counts, cash balances and the matching
            documents. Discrepancies are reported as exceptions, never corrected automatically.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {job && <StatusBadge status={job.status} />}
          <Button onClick={reconcile} disabled={!canRun || running}>
            {running ? "Reconciling…" : run ? "Re-run reconciliation" : "Run reconciliation"}
          </Button>
        </div>
      </header>

      {error && <Alert>{error}</Alert>}
      {!canRun && <Alert kind="info">Your role can view reconciled results but not start a reconciliation run.</Alert>}
      {none && !run && (
        <Alert kind="info">
          No reconciliation has been run yet. Commit data in the{" "}
          <Link className="underline" href="/app/data-hub">Business Data Hub</Link>, then run reconciliation.
        </Alert>
      )}
      {!run && !none && !error && <Spinner />}

      {run && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span>Run {fmtDate(run.finished_at)}</span>
            <span>· period {run.period_start} to {run.period_end} (exclusive)</span>
            <span>· {run.source_version_count} dataset versions</span>
            <code className="text-xs" title="Fingerprint of the committed dataset versions used">{run.data_fingerprint.slice(0, 12)}…</code>
            {run.is_synthetic && <Badge tone="amber">Synthetic data</Badge>}
            {run.summary.trial_balance.balanced ? <Badge tone="green">Ledger balanced</Badge> : <Badge tone="red">Ledger NOT balanced</Badge>}
          </div>
          {run.stale && (
            <Alert kind="warning">
              Committed data has changed since this run. Figures below describe the earlier data; re-run reconciliation
              to refresh them.
            </Alert>
          )}

          <nav className="flex flex-wrap gap-1 border-b border-slate-200" aria-label="Explorer sections">
            {TABS.map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)} aria-current={tab === k ? "page" : undefined}
                className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === k ? "border-brand-600 font-medium text-brand-700" : "border-transparent text-slate-600 hover:text-ink"}`}>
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
