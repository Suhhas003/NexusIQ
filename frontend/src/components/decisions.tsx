"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, CircleDashed, Download, ExternalLink, FileText, Link2, XCircle } from "lucide-react";
import { fmtMoney as fmtMoney2 } from "@/components/chart";
import { Badge, Button, Card, type Tone } from "@/components/ui";
import { errorMessage, type C5Approval, type C5Decision, type C5Execution, type C5Gate, type C5Status } from "@/lib/api";
import { useAuth } from "@/lib/auth";

/** Whole currency units: plan and outcome figures are estimates, paise would be false precision. */
export const money = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : fmtMoney2(Math.round(v)).replace(/\.00$/, "");
export const pct = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`);
export const signed = (v: number, f: (x: number) => string = money) => (v > 0 ? `+${f(v)}` : v < 0 ? `−${f(-v)}` : f(0));
export const fmtDay = (s: string | null | undefined) => (s ? new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");

export const STATUS: Record<C5Status, { label: string; tone: Tone }> = {
  pending_approval: { label: "Waiting for approval", tone: "amber" },
  approved: { label: "Approved", tone: "green" },
  rejected: { label: "Rejected", tone: "red" },
  superseded: { label: "Superseded", tone: "slate" },
  executing: { label: "In execution", tone: "brand" },
  closed: { label: "Closed", tone: "slate" },
};

export const ALT_LABEL: Record<string, string> = {
  balanced: "Balanced", cash_conservative: "Cash-conservative", service_first: "Service-first",
  reorder_point_baseline: "Reorder-point rule",
};

export const ACTION_LABEL: Record<string, string> = {
  place_purchase_order: "Order", pay_supplier: "Pay supplier", accept_shortfall: "Accept shortfall", no_order: "No order",
};

export const EVENT_LABEL: Record<string, string> = {
  order_placed: "Order placed", order_received: "Goods received", payment_made: "Supplier paid",
  action_skipped: "Skipped", note: "Note",
};

export const GATE_LABEL: Record<string, string> = {
  record_integrity: "Record integrity", plan_feasible: "Plan passes every constraint", data_current: "Data unchanged",
  evidence_readiness: "Evidence readiness", evidence_current: "Evidence on the same data", stress_tested: "Stress-tested",
  modified_orders: "Orders modified", synthetic_data: "Synthetic data", separation_of_duties: "Separation of duties",
};

export function StatusPill({ status }: { status: C5Status }) {
  const s = STATUS[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** Decisions list for the left column, filtered by status. */
export function DecisionList({ statuses, selectedId, onOpen, title, empty, reloadKey }: {
  statuses?: string; selectedId?: string | null; onOpen: (id: string) => void; title: string; empty: ReactNode;
  reloadKey?: number;
}) {
  const { api } = useAuth();
  const [items, setItems] = useState<C5Decision[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setItems((await api.decisions(statuses, 100, 0)).items); } catch (e) { setErr(errorMessage(e)); }
  }, [api, statuses]);
  useEffect(() => { load(); }, [load, reloadKey]);
  return (
    <Card title={title} icon={FileText}>
      {err && <p className="text-sm text-red-600">{err}</p>}
      {!items ? <p className="text-sm text-slate-500">Loading…</p> : !items.length ? <div className="text-sm text-slate-500">{empty}</div> : (
        <ul className="-mx-2 space-y-1">
          {items.map((d) => (
            <li key={d.id}>
              <button onClick={() => onOpen(d.id)}
                className={`w-full rounded-xl px-2.5 py-2 text-left transition-colors ${d.id === selectedId ? "bg-brand-50 ring-1 ring-brand-200" : "hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-ink">{d.ref}</span>
                  <StatusPill status={d.status} />
                </div>
                <p className="mt-0.5 truncate text-sm text-slate-700">{d.title}</p>
                <p className="text-xs text-slate-500 tnum">{money(d.purchase_spend)} · {d.order_lines ?? 0} order line(s)
                  {d.stale && <span className="text-amber-700"> · data changed</span>}
                  {d.feasible === false && <span className="text-red-600"> · fails a constraint</span>}</p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function GateList({ gates }: { gates: C5Gate[] }) {
  return (
    <ul className="space-y-1.5">
      {gates.map((g) => {
        const Icon = g.passed ? CheckCircle2 : g.severity === "hard" ? XCircle : AlertTriangle;
        const c = g.passed ? "text-brand-600" : g.severity === "hard" ? "text-red-600" : "text-amber-600";
        return (
          <li key={g.gate} className="flex gap-2 text-sm">
            <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${c}`} aria-hidden />
            <div>
              <span className="font-medium text-ink">{GATE_LABEL[g.gate] ?? g.gate}</span>
              {!g.passed && <span className={`ml-1.5 text-[11px] font-semibold uppercase ${c}`}>{g.severity === "hard" ? "blocks" : "acknowledge"}</span>}
              <p className="text-xs text-slate-600">{g.detail}</p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Hash({ h }: { h: string }) {
  return <code title={h} className="font-mono text-[10px] text-slate-400">{h.slice(0, 10)}…</code>;
}

/** The append-only approval and execution trails merged on one time line. */
export function Trail({ approvals, events }: { approvals: C5Approval[]; events: C5Execution[] }) {
  const rows = [
    ...approvals.map((a) => ({ at: a.created_at, key: `a${a.seq}`, node: (
      <>
        <p className="text-sm"><b className="capitalize">{a.action}</b> by {a.actor_name ?? "—"}
          <span className="text-slate-500"> ({a.actor_role?.replace("_", " ")})</span></p>
        {a.comment && <p className="text-sm text-slate-600">“{a.comment}”</p>}
        {a.action === "approved" && a.gates.some((g) => !g.passed) && (
          <p className="text-xs text-amber-700">Acknowledged: {a.gates.filter((g) => !g.passed).map((g) => GATE_LABEL[g.gate] ?? g.gate).join(", ")}</p>
        )}
        <p className="flex items-center gap-1 text-[10px] text-slate-400"><Link2 className="h-3 w-3" aria-hidden /> approval #{a.seq} <Hash h={a.entry_hash} /></p>
      </>
    ) })),
    ...events.map((e) => ({ at: e.created_at, key: `e${e.seq}`, node: (
      <>
        <p className="text-sm"><b>{EVENT_LABEL[e.event_type]}</b>{e.action_seq !== null && <> · action {e.action_seq}</>}{e.sku && <> · {e.sku}</>}
          <span className="text-slate-500"> on {e.event_date}</span></p>
        <p className="text-xs text-slate-600">{deviationText(e)}{e.note && <> · “{e.note}”</>}</p>
        <p className="flex items-center gap-1 text-[10px] text-slate-400"><Link2 className="h-3 w-3" aria-hidden /> execution #{e.seq} <Hash h={e.entry_hash} /></p>
      </>
    ) })),
  ].sort((x, y) => x.at.localeCompare(y.at));
  return (
    <ol className="relative space-y-3 border-l border-line pl-4">
      {rows.map((r) => (
        <li key={r.key} className="relative">
          <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full bg-brand-400 ring-4 ring-white" aria-hidden />
          <p className="text-[11px] text-slate-400">{fmtDay(r.at)}</p>
          {r.node}
        </li>
      ))}
    </ol>
  );
}

export function deviationText(e: C5Execution): string {
  const d = e.deviation;
  if (!d || Object.keys(d).length === 0) return e.quantity !== null ? `${e.quantity} units` : "";
  if (d.skipped) return "Skipped (planned " + (d.planned_qty ?? 0) + " units)";
  const parts: string[] = [];
  if (d.days_late !== undefined && d.days_late !== null) parts.push(d.days_late === 0 ? "on the planned date" : `${Math.abs(d.days_late)} day(s) ${d.days_late > 0 ? "late" : "early"}`);
  if (d.qty_diff) parts.push(`${d.qty_diff > 0 ? "+" : "−"}${Math.abs(d.qty_diff)} units vs plan`);
  if (d.amount_diff) parts.push(`${signed(d.amount_diff)} vs planned amount`);
  return parts.join(", ") || "as planned";
}

/** Download or open a report produced by the backend. */
export function useReport() {
  const { api } = useAuth();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = useCallback(async (key: string, format: "csv" | "json" | "html", decisionId?: string, name?: string) => {
    setBusy(`${key}.${format}`); setErr(null);
    try {
      const text = await api.exportReport(key, format, decisionId);
      const type = format === "html" ? "text/html" : format === "csv" ? "text/csv" : "application/json";
      const url = URL.createObjectURL(new Blob([text], { type }));
      if (format === "html") {
        window.open(url, "_blank", "noopener");
      } else {
        const a = document.createElement("a");
        a.href = url; a.download = `${name ?? key.replace(/_/g, "-")}.${format}`;
        document.body.appendChild(a); a.click(); a.remove();
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(null); }
  }, [api]);
  return { run, busy, err };
}

export function RecordExports({ id, refName }: { id: string; refName: string }) {
  const { run, busy, err } = useReport();
  const { can } = useAuth();
  if (!can("report:export")) return null;
  const name = refName.replace(/\s+/g, "-");
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" disabled={!!busy} onClick={() => run("decision_record", "html", id, name)}>
        <ExternalLink className="h-4 w-4" aria-hidden /> Printable record
      </Button>
      <Button variant="secondary" disabled={!!busy} onClick={() => run("decision_record", "json", id, name)}>
        <Download className="h-4 w-4" aria-hidden /> JSON
      </Button>
      {err && <span className="text-xs text-red-600">{err}</span>}
    </div>
  );
}

export function NavLinks({ id }: { id: string }) {
  return (
    <div className="flex flex-wrap gap-3 text-sm">
      <Link className="text-brand-700 hover:underline" href={`/app/decisions?id=${id}`}>Assurance record</Link>
      <Link className="text-brand-700 hover:underline" href={`/app/approvals?id=${id}`}>Approval &amp; execution</Link>
      <Link className="text-brand-700 hover:underline" href={`/app/outcomes?id=${id}`}>Outcome evaluation</Link>
    </div>
  );
}

export function EmptyState({ icon: Icon = CircleDashed, title, children }: { icon?: typeof CircleDashed; title: string; children: ReactNode }) {
  return (
    <Card>
      <div className="flex flex-col items-center gap-2 py-12 text-center text-slate-500">
        <Icon className="h-10 w-10 text-brand-400" aria-hidden />
        <p className="font-medium text-ink">{title}</p>
        <div className="max-w-md text-sm">{children}</div>
      </div>
    </Card>
  );
}

/** Read the ?id= of the page once, and keep it in the URL when it changes. */
export function useIdParam(path: string): [string | null, (id: string | null) => void] {
  const [id, setId] = useState<string | null>(null);
  useEffect(() => { setId(new URLSearchParams(window.location.search).get("id")); }, []);
  const set = useCallback((v: string | null) => {
    setId(v);
    window.history.replaceState(null, "", v ? `${path}?id=${v}` : path);
  }, [path]);
  return [id, set];
}
