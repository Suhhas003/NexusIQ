"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { EChart, fmtMoney, fmtNum } from "@/components/chart";
import { Pager, Stat, StatusBadge, Table, Td, cell } from "@/components/data";
import { Alert, Badge, Button, Card, Field, Select, Spinner } from "@/components/ui";
import {
  errorMessage,
  type CaseDetail,
  type JournalEntry,
  type Page,
  type ProcessOverview,
  type ReconException,
  type RunDetail,
  type Stats,
  type TrialBalance,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

const POLICY_NAME: Record<string, string> = {
  THREE_WAY_AFTER_GR: "3-way, invoice after receipt", THREE_WAY_BEFORE_GR: "3-way, invoice before receipt",
  TWO_WAY: "2-way", CONSIGNMENT: "consignment", REFERENCE: "no policy (reference model)",
};

const CHECK_LABELS: Record<string, string> = {
  ledger_balance: "Ledger balances",
  inventory_rollforward: "Inventory roll-forward",
  cash_rollforward: "Cash roll-forward",
  three_way_match: "Three-way match (PO / receipt / invoice)",
  order_to_cash: "Order-to-cash match",
  payments: "Payments & overdue items",
  process_conformance: "Process conformance",
  posting: "Posting coverage",
};

const CHECK_TONE = { pass: "green", warn: "amber", fail: "red" } as const;

function stat(s: Stats | undefined, unit = "d") {
  if (!s || !s.count) return "—";
  return `${s.median}${unit} median · ${s.mean}${unit} mean · p90 ${s.p90}${unit}`;
}

// ---------------------------------------------------------------- reconciliation

export function ReconciliationTab({ run }: { run: RunDetail }) {
  const { api } = useAuth();
  const [check, setCheck] = useState("");
  const [severity, setSeverity] = useState("");
  const [page, setPage] = useState<Page<ReconException> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback((offset = 0) => {
    api.runExceptions(run.id, { check: check || undefined, severity: severity || undefined, limit: 25, offset })
      .then(setPage).catch((e) => setError(errorMessage(e)));
  }, [api, run.id, check, severity]);
  useEffect(() => { load(); }, [load]);

  const s = run.summary;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Journal entries" value={fmtNum(s.journal_entries)} />
        <Stat label="Errors" value={s.exceptions.error ?? 0} tone={s.exceptions.error ? "red" : "green"} />
        <Stat label="Warnings" value={s.exceptions.warning ?? 0} tone={s.exceptions.warning ? "amber" : undefined} />
        <Stat label="Info" value={s.exceptions.info ?? 0} />
      </div>
      <Card title="Checks">
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(s.checks).map(([k, c]) => (
            <button key={k} onClick={() => setCheck(check === k ? "" : k)}
              className={`rounded-2xl border p-3 text-left transition-colors ${check === k ? "border-brand-300 bg-brand-50 ring-1 ring-brand-200" : "border-line bg-white hover:bg-slate-50"}`}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium text-ink">{CHECK_LABELS[k] ?? k}</span>
                <Badge tone={CHECK_TONE[c.status]}>{c.status}</Badge>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {c.errors} errors · {c.warnings} warnings · {c.info} info
              </p>
            </button>
          ))}
        </div>
      </Card>
      <Card title={`Exceptions${check ? ` — ${CHECK_LABELS[check] ?? check}` : ""}`} actions={
        <Select id="exsev" aria-label="Severity" value={severity} onChange={(e) => setSeverity(e.target.value)}>
          <option value="">All severities</option>
          <option value="error">Errors</option>
          <option value="warning">Warnings</option>
          <option value="info">Info</option>
        </Select>
      }>
        {error && <Alert>{error}</Alert>}
        {!page ? <Spinner /> : (
          <>
            <Table head={["Severity", "Check", "Code", "Object", "Finding", "Amount", "Qty"]} empty={page.items.length === 0}>
              {page.items.map((x) => (
                <tr key={x.id}>
                  <Td><StatusBadge status={x.severity} /></Td>
                  <Td>{CHECK_LABELS[x.check] ?? x.check}</Td>
                  <Td><code className="text-xs">{x.code}</code></Td>
                  <Td>{x.object_type}: <span className="font-medium">{x.object_key}</span></Td>
                  <td className="min-w-80 px-3 py-1.5 text-slate-700">{x.message}</td>
                  <Td>{x.amount !== null ? fmtMoney(x.amount) : "—"}</Td>
                  <Td>{x.quantity !== null ? fmtNum(x.quantity) : "—"}</Td>
                </tr>
              ))}
            </Table>
            <Pager page={page} onPage={load} />
          </>
        )}
      </Card>
      <Card title="Assumptions used by this run">
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
          {run.assumptions.map((a) => <li key={a}>{a}</li>)}
        </ul>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- ledger

export function LedgerTab({ run }: { run: RunDetail }) {
  const { api } = useAuth();
  const [asOf, setAsOf] = useState("");
  const [tb, setTb] = useState<TrialBalance>(run.summary.trial_balance);
  const [account, setAccount] = useState("");
  const [key, setKey] = useState("");
  const [entries, setEntries] = useState<Page<JournalEntry> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!asOf) { setTb(run.summary.trial_balance); return; }
    api.trialBalance(asOf).then(setTb).catch((e) => setError(errorMessage(e)));
  }, [api, asOf, run.summary.trial_balance]);

  const loadEntries = useCallback((offset = 0) => {
    api.journal({ account: account || undefined, source_key: key || undefined, limit: 20, offset })
      .then(setEntries).catch((e) => setError(errorMessage(e)));
  }, [api, account, key]);
  useEffect(() => { loadEntries(); }, [loadEntries]);

  return (
    <div className="space-y-5">
      {error && <Alert>{error}</Alert>}
      <Card title="Trial balance" actions={
        <div className="flex items-end gap-2">
          <Field id="asof" label="As at close of" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
          {asOf && <Button variant="secondary" onClick={() => setAsOf("")}>End of data</Button>}
        </div>
      }>
        <Table head={["Account", "Name", "Type", "Debit", "Credit", "Balance"]}>
          {tb.accounts.map((a) => (
            <tr key={a.account}>
              <Td><button className="text-brand-700 underline" onClick={() => setAccount(a.account)}>{a.account}</button></Td>
              <Td>{a.name}</Td>
              <Td>{a.type}</Td>
              <Td className="text-right tabular-nums">{fmtMoney(a.debit)}</Td>
              <Td className="text-right tabular-nums">{fmtMoney(a.credit)}</Td>
              <Td className="text-right font-medium tabular-nums">{fmtMoney(a.balance)}</Td>
            </tr>
          ))}
          <tr className="bg-slate-50 font-semibold">
            <Td>Total</Td><Td>{tb.balanced ? "Balanced" : "NOT balanced"}</Td><Td>{""}</Td>
            <Td className="text-right tabular-nums">{fmtMoney(tb.total_debit)}</Td>
            <Td className="text-right tabular-nums">{fmtMoney(tb.total_credit)}</Td><Td>{""}</Td>
          </tr>
        </Table>
        <p className="mt-2 text-xs text-slate-500">
          Opening balances are dated the day before the period starts. Balances are signed by the account&apos;s normal
          side (assets and expenses debit; liabilities, equity and income credit).
        </p>
      </Card>
      <Card title="Journal" actions={
        <div className="flex flex-wrap items-end gap-2">
          <Select id="acct" aria-label="Account" value={account} onChange={(e) => setAccount(e.target.value)}>
            <option value="">All accounts</option>
            {run.summary.trial_balance.accounts.map((a) => <option key={a.account} value={a.account}>{a.account} {a.name}</option>)}
          </Select>
          <Field id="srckey" label="Source key starts with" value={key} placeholder="e.g. GRN-00012"
            onChange={(e) => setKey(e.target.value.trim())} />
        </div>
      }>
        {!entries ? <Spinner /> : (
          <>
            <Table head={["#", "Date", "Rule", "Source", "Description", "Postings"]} empty={entries.items.length === 0}>
              {entries.items.map((e) => (
                <tr key={e.entry_no}>
                  <Td>{e.entry_no}</Td>
                  <Td>{e.entry_date}</Td>
                  <Td><code className="text-xs">{e.rule}</code></Td>
                  <Td>{e.source_type}: {e.source_key}</Td>
                  <td className="min-w-64 px-3 py-1.5 text-slate-700">{e.description}</td>
                  <td className="px-3 py-1.5">
                    <table className="text-xs tabular-nums">
                      <tbody>
                        {e.postings.map((p) => (
                          <tr key={p.line_no}>
                            <td className="pr-2">{p.account}</td>
                            <td className="pr-2 text-right">{Number(p.debit) ? `Dr ${fmtNum(p.debit)}` : ""}</td>
                            <td className="text-right">{Number(p.credit) ? `Cr ${fmtNum(p.credit)}` : ""}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </td>
                </tr>
              ))}
            </Table>
            <Pager page={entries} onPage={loadEntries} />
          </>
        )}
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- roll-forwards

export function RollforwardTab({ run }: { run: RunDetail }) {
  const s = run.summary;
  const cashChart = useMemo<EChartsOption>(() => ({
    grid: { left: 70, right: 20, top: 30, bottom: 40 },
    tooltip: { trigger: "axis" },
    legend: { top: 0 },
    xAxis: { type: "category", data: s.cash_daily.map((d) => d.date) },
    yAxis: { type: "value" },
    series: [{ name: "Closing cash (from payments)", type: "line", showSymbol: false,
      data: s.cash_daily.map((d) => Number(d.closing)) }],
  }), [s.cash_daily]);

  return (
    <div className="space-y-5">
      <Card title="Inventory roll-forward (units)">
        <Table head={["SKU", "From", "To", "Opening", "+ Receipts", "− Shipments", "= Expected", "Counted", "Difference", "Value", ""]}>
          {s.inventory_rollforward.map((r) => (
            <tr key={`${r.sku}${r.from}`} className={r.ok ? "" : "bg-red-50/50"}>
              <Td>{String(r.sku)}</Td><Td>{String(r.from)}</Td><Td>{String(r.to)}</Td>
              <Td className="text-right">{fmtNum(r.opening as string)}</Td>
              <Td className="text-right">{fmtNum(r.receipts as string)}</Td>
              <Td className="text-right">{fmtNum(r.shipments as string)}</Td>
              <Td className="text-right">{fmtNum(r.expected_closing as string)}</Td>
              <Td className="text-right">{fmtNum(r.snapshot_closing as string)}</Td>
              <Td className={`text-right ${r.ok ? "" : "font-semibold text-red-700"}`}>{fmtNum(r.difference as string)}</Td>
              <Td className="text-right">{fmtMoney(r.difference_value as string | null)}</Td>
              <Td>{r.ok ? <Badge tone="green">ok</Badge> : <Badge tone="red">mismatch</Badge>}</Td>
            </tr>
          ))}
        </Table>
      </Card>
      <Card title="Cash roll-forward">
        <Table head={["From", "To", "Opening", "+ Receipts", "− Payments", "= Expected", "Bank balance", "Difference", ""]}>
          {s.cash_rollforward.map((r) => (
            <tr key={String(r.from)}>
              <Td>{String(r.from)}</Td><Td>{String(r.to)}</Td>
              <Td className="text-right">{fmtMoney(r.opening as string)}</Td>
              <Td className="text-right">{fmtMoney(r.receipts as string)}</Td>
              <Td className="text-right">{fmtMoney(r.payments as string)}</Td>
              <Td className="text-right">{fmtMoney(r.expected_closing as string)}</Td>
              <Td className="text-right">{fmtMoney(r.snapshot_closing as string)}</Td>
              <Td className="text-right">{fmtMoney(r.difference as string)}</Td>
              <Td>{r.ok ? <Badge tone="green">ok</Badge> : <Badge tone="red">mismatch</Badge>}</Td>
            </tr>
          ))}
        </Table>
        {s.cash_daily.length > 0 && <div className="mt-4"><EChart option={cashChart} ariaLabel="Daily closing cash" /></div>}
      </Card>
      <Card title="Open items at the end of the data">
        <div className="grid gap-4 md:grid-cols-2">
          {(["AR", "AP"] as const).map((t) => (
            <div key={t}>
              <p className="mb-1 text-sm font-medium">{t === "AR" ? "Receivables" : "Payables"} ({s.aging[t].open_count} open invoices)</p>
              <Table head={["Bucket (days overdue)", "Outstanding"]}>
                {Object.entries(s.aging[t].buckets).map(([b, v]) => (
                  <tr key={b}><Td>{b}</Td><Td className="text-right">{fmtMoney(v)}</Td></tr>
                ))}
              </Table>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- processes

export function ProcessTab({ onOpenCase }: { onOpenCase: () => void }) {
  const { api } = useAuth();
  const [ov, setOv] = useState<ProcessOverview | null>(null);
  const [proc, setProc] = useState("P2P");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.processOverview().then(setOv).catch((e) => setError(errorMessage(e))); }, [api]);

  const info = ov?.process.processes[proc];
  const dfgChart = useMemo<EChartsOption | null>(() => {
    if (!info?.dfg) return null;
    const acts = Array.from(new Set(info.dfg.flatMap((e) => [e.from, e.to])));
    const order = info.reference_model ?? [];
    acts.sort((a, b) => (order.indexOf(a) + 100 * +(order.indexOf(a) < 0)) - (order.indexOf(b) + 100 * +(order.indexOf(b) < 0)));
    const max = Math.max(...info.dfg.map((e) => e.count));
    return {
      tooltip: { formatter: (p: unknown) => {
        const d = (p as { data: { name?: string; source?: string; target?: string; value?: number; hours?: number | null } }).data;
        return d.source ? `${d.source} → ${d.target}<br/>${d.value} transitions<br/>mean ${d.hours ?? "—"} h` : `${d.name}<br/>${d.value} events`;
      } },
      series: [{
        type: "graph", layout: "none", roam: true, edgeSymbol: ["none", "arrow"], edgeSymbolSize: 8,
        label: { show: true, position: "bottom", fontSize: 11 },
        data: acts.map((a, i) => ({ name: a, x: i * 160, y: (i % 2) * 60, value: info.activities[a] ?? 0,
          symbolSize: 18 })),
        links: info.dfg.map((e) => ({ source: e.from, target: e.to, value: e.count, hours: e.mean_hours,
          lineStyle: { width: 1 + (5 * e.count) / max, curveness: 0.2 } })),
      }],
    } as EChartsOption;
  }, [info]);

  if (error) return <Alert>{error}</Alert>;
  if (!ov || !info) return <Spinner />;
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        {Object.keys(ov.process.processes).map((p) => (
          <Button key={p} variant={p === proc ? "primary" : "secondary"} onClick={() => setProc(p)}>{p}</Button>
        ))}
        {info.engine && <span className="text-xs text-slate-500">Discovery: {info.engine}</span>}
      </div>
      {info.discovery_error && <Alert kind="warning">Process discovery failed: {info.discovery_error}</Alert>}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Cases" value={fmtNum(info.cases)} />
        <Stat label="Completed (reached final step)" value={fmtNum(info.completed_cases)} />
        <Stat label="Median case duration" value={info.case_duration_days.median !== null ? `${info.case_duration_days.median} days` : "—"} />
        <Stat label="Cases violating order" value={info.conformance.cases_with_violations}
          tone={info.conformance.cases_with_violations ? "amber" : "green"} />
      </div>
      {dfgChart && (
        <Card title="Directly-follows graph (frequency; hover for mean waiting time)">
          <EChart option={dfgChart} height={260} ariaLabel={`${proc} directly-follows graph`} />
        </Card>
      )}
      <Card title="Variants">
        <Table head={["Cases", "Share", "Activity sequence"]}>
          {(info.variants ?? []).slice(0, 10).map((v) => (
            <tr key={v.activities.join(">")}>
              <Td>{v.cases}</Td>
              <Td>{((100 * v.cases) / info.cases).toFixed(1)}%</Td>
              <td className="px-3 py-1.5 text-slate-700">{v.activities.join(" → ")}</td>
            </tr>
          ))}
        </Table>
        <p className="mt-2 text-xs text-slate-500">
          Reference model: {info.reference_model?.join(" → ") ?? "none"}. Cases still in progress at the end of the data
          end early; they are not violations.
          {info.conformance.policies && Object.keys(info.conformance.policies).some((p) => p !== "REFERENCE") && (
            <> Cases with a matching policy are checked against the order that policy requires:{" "}
              {Object.entries(info.conformance.policies).map(([p, n]) => `${POLICY_NAME[p] ?? p} ${n}`).join(", ")}.</>
          )}
        </p>
      </Card>
      <Card title="Transitions">
        <Table head={["From", "To", "Count", "Mean wait (hours)"]}>
          {(info.dfg ?? []).map((e) => (
            <tr key={`${e.from}>${e.to}`}><Td>{e.from}</Td><Td>{e.to}</Td><Td>{e.count}</Td><Td>{e.mean_hours ?? "—"}</Td></tr>
          ))}
        </Table>
      </Card>
      {proc === "P2P" && (
        <Card title="Purchase orders: three-way match status" actions={<Button variant="secondary" onClick={onOpenCase}>Look up a case</Button>}>
          <POTable rows={ov.purchase_orders} />
        </Card>
      )}
    </div>
  );
}

function POTable({ rows }: { rows: Record<string, string>[] }) {
  const [onlyIssues, setOnlyIssues] = useState(true);
  const shown = rows.filter((r) => !onlyIssues || r.status !== "matched");
  return (
    <>
      <label className="mb-2 flex items-center gap-2 text-sm text-slate-600">
        <input type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />
        Only orders that are not fully matched ({rows.filter((r) => r.status !== "matched").length} of {rows.length})
      </label>
      <Table head={["PO", "Supplier", "Ordered", "Received", "Received value", "Invoiced", "Variance", "Status"]} empty={shown.length === 0}>
        {shown.map((r) => (
          <tr key={r.po_number}>
            <Td>{r.po_number}</Td><Td>{r.supplier}</Td>
            <Td className="text-right">{fmtNum(r.ordered_qty)}</Td><Td className="text-right">{fmtNum(r.received_qty)}</Td>
            <Td className="text-right">{fmtMoney(r.received_value)}</Td><Td className="text-right">{fmtMoney(r.invoiced)}</Td>
            <Td className={`text-right ${Number(r.variance) > 0 ? "font-semibold text-red-700" : ""}`}>{fmtMoney(r.variance)}</Td>
            <Td><Badge tone={r.status === "matched" ? "green" : r.status === "over_invoiced" ? "red" : "amber"}>{r.status.replace("_", " ")}</Badge></Td>
          </tr>
        ))}
      </Table>
    </>
  );
}

// ---------------------------------------------------------------- suppliers & customers

export function PartnersTab({ run }: { run: RunDetail }) {
  const s = run.summary;
  return (
    <div className="space-y-5">
      <Card title="Suppliers: declared terms vs observed behaviour">
        <Table head={["Supplier", "POs", "Declared lead time", "Observed lead time (first receipt − order date)", "On time", "Partial deliveries", "Declared terms", "Declared capacity/week"]}>
          {s.suppliers.map((x) => (
            <tr key={x.supplier}>
              <Td><span className="font-medium">{x.supplier}</span> {x.name}</Td>
              <Td>{x.purchase_orders}</Td>
              <Td>{x.declared_lead_time_days !== null ? `${x.declared_lead_time_days} d` : <Badge tone="amber">not declared</Badge>}</Td>
              <Td>{stat(x.observed_lead_time_days)} <span className="text-slate-400">(n={x.observed_lead_time_days.count})</span></Td>
              <Td>{x.on_time_pct !== null ? `${x.on_time_pct}%` : "—"}</Td>
              <Td>{x.partial_delivery_pct !== null ? `${x.partial_delivery_pct}%` : "—"}</Td>
              <Td>{x.declared_payment_terms_days !== null ? `${x.declared_payment_terms_days} d` : <Badge tone="amber">not declared</Badge>}</Td>
              <Td>{x.declared_capacity_per_week !== null ? fmtNum(x.declared_capacity_per_week) : <Badge tone="amber">not declared</Badge>}</Td>
            </tr>
          ))}
        </Table>
        <p className="mt-2 text-xs text-slate-500">
          Observed values are descriptive statistics of the committed records, not forecasts. On time = first receipt
          on or before the PO&apos;s promised date.
        </p>
      </Card>
      <Card title="Customers: payment behaviour">
        <Table head={["Customer", "Segment", "Terms", "Invoiced", "Paid invoices", "Days to pay", "Days late (negative = early)", "Paid late"]}>
          {s.customers.map((x) => (
            <tr key={x.customer} className={x.paid_late_pct !== null && x.paid_late_pct > 50 ? "bg-amber-50/60" : ""}>
              <Td><span className="font-medium">{x.customer}</span> {x.name}</Td>
              <Td>{x.segment ?? "—"}</Td>
              <Td>{x.terms_days !== null ? `${x.terms_days} d` : "—"}</Td>
              <Td className="text-right">{fmtMoney(x.invoiced)}</Td>
              <Td>{x.paid_invoices}</Td>
              <Td>{stat(x.days_to_pay)}</Td>
              <Td>{stat(x.days_late)}</Td>
              <Td>{x.paid_late_pct !== null ? `${x.paid_late_pct}%` : "—"}</Td>
            </tr>
          ))}
        </Table>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- case lookup

export function CaseTab() {
  const { api } = useAuth();
  const [q, setQ] = useState("");
  const [c, setC] = useState<CaseDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function look(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setC(null);
    try { setC(await api.processCase(q.trim())); } catch (err) { setError(errorMessage(err)); }
  }

  return (
    <div className="space-y-5">
      <Card title="Look up a case">
        <form onSubmit={look} className="flex flex-wrap items-end gap-2">
          <Field id="caseid" label="Purchase or sales order number" value={q} placeholder="e.g. PO-00015 or SO-00001"
            onChange={(e) => setQ(e.target.value)} />
          <Button type="submit" disabled={!q.trim()}>Open</Button>
        </form>
        {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      </Card>
      {c && (
        <>
          <Card title={`${c.process ?? ""} case ${c.case_id}: events`}>
            <ol className="space-y-1 text-sm">
              {c.events.map((e) => (
                <li key={e.event_id} className="flex flex-wrap gap-2">
                  <span className="w-44 text-slate-500">{new Date(e.timestamp).toLocaleString()}</span>
                  <span className="font-medium">{e.activity}</span>
                  {e.object_id && <span className="text-slate-500">({e.object_type} {e.object_id})</span>}
                  {e.resource && <span className="text-slate-400">by {e.resource}</span>}
                </li>
              ))}
              {c.events.length === 0 && <li className="text-slate-500">No events in the event log for this case.</li>}
            </ol>
          </Card>
          {Object.entries(c.records).filter(([, rows]) => rows.length).map(([k, rows]) => (
            <Card key={k} title={k.replaceAll("_", " ")}>
              <Table head={Object.keys(rows[0]).filter((x) => !["created_at", "updated_at", "source_version_id"].includes(x))}>
                {rows.map((r, i) => (
                  <tr key={i}>
                    {Object.keys(rows[0]).filter((x) => !["created_at", "updated_at", "source_version_id"].includes(x))
                      .map((col) => <Td key={col}>{cell(r[col])}</Td>)}
                  </tr>
                ))}
              </Table>
            </Card>
          ))}
          <Card title="Journal entries posted for this case">
            <Table head={["#", "Date", "Rule", "Source", "Postings"]} empty={c.journal_entries.length === 0}>
              {c.journal_entries.map((j) => (
                <tr key={j.entry_no}>
                  <Td>{j.entry_no}</Td><Td>{j.date}</Td><Td><code className="text-xs">{j.rule}</code></Td>
                  <Td>{j.source_key}</Td>
                  <Td>{j.postings.map((p) => `${p.account} ${Number(p.debit) ? "Dr " + fmtNum(p.debit) : "Cr " + fmtNum(p.credit)}`).join(" · ")}</Td>
                </tr>
              ))}
            </Table>
          </Card>
        </>
      )}
    </div>
  );
}
