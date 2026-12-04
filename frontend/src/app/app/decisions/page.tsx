"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle, BookCheck, CheckCircle2, FileSearch, FlaskConical, Hash, History, ListOrdered, Quote, ShieldCheck,
  XCircle,
} from "lucide-react";
import { Accent } from "@/components/brand";
import { SyntheticBadge, Table, Td } from "@/components/data";
import {
  ACTION_LABEL, ALT_LABEL, DecisionList, EmptyState, NavLinks, RecordExports, StatusPill, Trail, fmtDay, money, pct,
  useIdParam,
} from "@/components/decisions";
import { Alert, Badge, Card, PageHeader, Skeleton } from "@/components/ui";
import { errorMessage, type C5Assurance, type C5DecisionDetail, type C5Record } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function DecisionsPage() {
  const { api } = useAuth();
  const [id, setId] = useIdParam("/app/decisions");
  const [d, setD] = useState<C5DecisionDetail | null>(null);
  const [a, setA] = useState<C5Assurance | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (x: string) => {
    setError(null); setD(null); setA(null);
    try {
      const [det, ass] = await Promise.all([api.decision(x), api.assurance(x)]);
      setD(det); setA(ass);
    } catch (e) { setError(errorMessage(e)); }
  }, [api]);
  useEffect(() => { if (id) load(id); }, [id, load]);

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C5</Badge>{d && <SyntheticBadge synthetic={d.is_synthetic} />}</>}
        title={<>Decision <Accent>assurance</Accent> records</>}
        subtitle="What was decided, on which evidence, estimates and plan — each cited by hash — and who approved, executed and evaluated it."
      />
      {error && <Alert>{error}</Alert>}
      <div className="grid gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
        <DecisionList title="Records" selectedId={id} onOpen={setId}
          empty={<>No decisions yet. Create one from a plan in <Link className="text-brand-700 underline" href="/app/planner">Planner &amp; Scenarios</Link>.</>} />
        <div className="min-w-0 space-y-6">
          {!id ? (
            <EmptyState icon={BookCheck} title="No record selected">
              A Decision Assurance Record is created when a plan alternative is put forward for approval. It is never edited:
              changes create a new revision, and approvals and execution are append-only.
            </EmptyState>
          ) : !d || !a ? <Skeleton className="h-96" /> : (
            <>
              <Header d={d} a={a} onOpen={setId} />
              <Verification a={a} />
              <Evidence rec={d.record} />
              <PlanCard rec={d.record} />
              <StressCard rec={d.record} />
              <Card title="Approval and execution trail" icon={History}
                actions={<span className="text-xs text-slate-500">Append-only · each entry hashes the previous one</span>}>
                <Trail approvals={d.approvals} events={d.execution_events} />
              </Card>
              <Outcomes d={d} />
              <Caveats rec={d.record} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Header({ d, a, onOpen }: { d: C5DecisionDetail; a: C5Assurance; onOpen: (id: string) => void }) {
  const rec = d.record;
  return (
    <section className="card relative overflow-hidden p-6 animate-rise">
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-200/40 blur-3xl" aria-hidden />
      <div className="relative space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm font-semibold">{d.ref}</span>
          <StatusPill status={d.status} />
          <Badge tone={a.verification.intact ? "green" : "red"}>{a.verification.intact ? "Integrity verified" : "Integrity check FAILED"}</Badge>
          {d.stale && <Badge tone="amber">Data changed since the plan</Badge>}
          {rec.plan.modified && <Badge tone="violet">Modified orders</Badge>}
        </div>
        <h2 className="text-xl font-semibold tracking-tight text-ink">{d.title}</h2>
        <p className="text-sm text-slate-600">Requested by {rec.decision.created_by.name} on {fmtDay(rec.decision.created_at)} ·
          {" "}{ALT_LABEL[rec.plan.alternative] ?? rec.plan.alternative} alternative · plan period {rec.data.plan_start} to {rec.data.plan_end}
          {d.parent_id && <> · revision {d.revision} of <button className="text-brand-700 underline" onClick={() => onOpen(d.parent_id!)}>an earlier record</button></>}
          {d.children.length > 0 && <> · superseded by <button className="text-brand-700 underline" onClick={() => onOpen(d.children[0])}>a revision</button></>}</p>
        {d.rationale && <p className="flex gap-2 text-sm text-slate-700"><Quote className="h-4 w-4 shrink-0 text-slate-400" aria-hidden />{d.rationale}</p>}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          <Metric label="Purchase spend" value={money(rec.plan.metrics.purchase_spend)} />
          <Metric label="Contribution" value={money(rec.plan.metrics.contribution)} />
          <Metric label="Fill rate" value={pct(rec.plan.metrics.fill_rate)} />
          <Metric label="Lowest cash" value={money(rec.plan.metrics.lowest_cash)} />
          <Metric label="Reserve" value={money(rec.plan.metrics.cash_floor)} />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <NavLinks id={d.id} />
          <RecordExports id={d.id} refName={d.ref} />
        </div>
        <p className="flex items-center gap-1 font-mono text-[11px] text-slate-400" title={d.record_hash}>
          <Hash className="h-3 w-3" aria-hidden /> record SHA-256 {d.record_hash}
        </p>
      </div>
    </section>
  );
}

const Metric = ({ label, value }: { label: string; value: string }) => (
  <div className="rounded-xl border border-line bg-white/80 px-3 py-2">
    <p className="text-xs text-slate-500">{label}</p>
    <p className="text-base font-semibold tracking-tight tnum">{value}</p>
  </div>
);

const CHECK_LABEL: Record<string, string> = {
  record_hash: "Record hash", artifacts: "Cited artifacts", approval_chain: "Approval trail", execution_chain: "Execution trail",
};
const KIND_LABEL: Record<string, string> = {
  plan: "C4 plan", evidence_snapshot: "C2 evidence snapshot", intervention: "C3 promotion analysis", scenario_run: "C4 stress test",
};

function Verification({ a }: { a: C5Assurance }) {
  const v = a.verification;
  return (
    <Card title="Integrity verification" icon={ShieldCheck}
      actions={<span className="text-xs text-slate-500">Recomputed {fmtDay(v.verified_at)}</span>}>
      <div className="grid gap-2 sm:grid-cols-2">
        {v.checks.map((c) => (
          <div key={c.check} className={`flex gap-2 rounded-xl border px-3 py-2 ${c.passed ? "border-brand-100 bg-brand-50/50" : "border-red-200 bg-red-50"}`}>
            {c.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-hidden /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden />}
            <div><p className="text-sm font-medium">{CHECK_LABEL[c.check] ?? c.check}</p><p className="text-xs text-slate-600">{c.detail}</p></div>
          </div>
        ))}
      </div>
      <p className={`mt-3 text-sm ${v.data_current ? "text-slate-600" : "text-amber-800"}`}>{v.data_note}.</p>
      <div className="mt-3">
        <Table head={["Cited artifact", "Id", "Cited SHA-256", "Matches"]}>
          {v.artifacts.map((x) => (
            <tr key={x.id}>
              <Td>{KIND_LABEL[x.kind] ?? x.kind}</Td>
              <Td><code className="text-[11px]">{x.id.slice(0, 8)}</code></Td>
              <Td><code className="text-[11px]" title={x.cited_hash}>{x.cited_hash.slice(0, 24)}…</code></Td>
              <Td>{x.passed ? <Badge tone="green">yes</Badge> : <Badge tone="red">{x.detail}</Badge>}</Td>
            </tr>
          ))}
        </Table>
      </div>
    </Card>
  );
}

const READY_TONE: Record<string, "green" | "amber" | "red"> = { READY: "green", CONDITIONAL: "amber", INSUFFICIENT: "red" };

function Evidence({ rec }: { rec: C5Record }) {
  return (
    <Card title="Evidence readiness (C2)" icon={FileSearch}>
      {!rec.evidence.length ? <p className="text-sm text-slate-600">No evidence-readiness evaluation covered the products in this plan when the record was made.</p> : (
        <Table head={["Product", "Readiness", "Recommended", "Not passed", "Same data as plan"]}>
          {rec.evidence.map((e) => (
            <tr key={e.snapshot_id}>
              <Td className="font-medium">{e.sku}</Td>
              <Td><Badge tone={READY_TONE[e.readiness_status] ?? "slate"}>{e.readiness_status}</Badge></Td>
              <Td>{e.recommended_action.replace(/_/g, " ").toLowerCase()}</Td>
              <Td className="whitespace-normal text-xs">{e.not_passed.map((i) => `${i.label} (${i.status.toLowerCase()})`).join(", ") || "—"}</Td>
              <Td>{e.same_data_as_plan ? "yes" : <span className="text-amber-700">no</span>}</Td>
            </tr>
          ))}
        </Table>
      )}
      {rec.causal && (
        <p className="mt-3 text-sm text-slate-600">C3 input: promotion analysis on {rec.causal.target_sku},{" "}
          <Badge tone="violet">{rec.causal.label === "CAUSAL_ESTIMATE" ? "causal estimate" : "predictive estimate"}</Badge></p>
      )}
    </Card>
  );
}

function PlanCard({ rec }: { rec: C5Record }) {
  const p = rec.plan;
  return (
    <Card title={`Decided plan · ${ALT_LABEL[p.alternative] ?? p.alternative}`} icon={ListOrdered}
      actions={<Badge tone="amber">{rec.labels.plan === "OPTIMISED_ON_FORECAST" ? "Optimised on a forecast" : rec.labels.plan}</Badge>}>
      <p className="text-sm text-slate-600">{p.description}. The planner recommended <b>{ALT_LABEL[p.recommended_by_planner ?? ""] ?? "none"}</b>
        {p.fallback_by_planner && <>, fallback <b>{ALT_LABEL[p.fallback_by_planner]}</b></>}.</p>
      {p.modifications.length > 0 && (
        <div className="mt-3">
          <p className="mb-1 text-sm font-medium">Modifications by the approver</p>
          <Table head={["Product", "Order day", "Before", "After"]}>
            {p.modifications.map((m, i) => (
              <tr key={i}><Td>{m.sku}</Td><Td>{m.day}</Td><Td>{m.before}</Td><Td className="font-semibold">{m.after}</Td></tr>
            ))}
          </Table>
        </div>
      )}
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {p.checks.map((c) => (
          <div key={c.constraint} className="flex gap-2 text-sm">
            {c.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" aria-hidden /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" aria-hidden />}
            <div><p className="font-medium">{c.constraint.replace(/_/g, " ")}</p><p className="text-xs text-slate-600">{c.detail}</p></div>
          </div>
        ))}
      </div>
      <div className="mt-4">
        <Table head={["#", "Date", "Action", "Product", "Supplier", "Qty", "Amount"]}>
          {p.actions.map((x) => (
            <tr key={x.seq}>
              <Td>{x.seq}</Td><Td>{x.date ?? "—"}</Td><Td>{ACTION_LABEL[x.action]}</Td><Td>{x.sku}</Td><Td>{x.supplier}</Td>
              <Td className="text-right">{x.qty}</Td><Td className="text-right">{money(x.amount)}</Td>
            </tr>
          ))}
        </Table>
      </div>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-slate-600">Alternatives the planner considered</summary>
        <div className="mt-2">
          <Table head={["Alternative", "Feasible", "Contribution", "Fill rate", "Lowest cash", "Spend"]}>
            {p.alternatives_considered.map((x) => (
              <tr key={x.key} className={x.key === p.alternative ? "bg-brand-50/60" : ""}>
                <Td>{ALT_LABEL[x.key] ?? x.key}</Td><Td>{x.feasible ? "yes" : "no"}</Td><Td>{money(x.contribution)}</Td>
                <Td>{pct(x.fill_rate)}</Td><Td>{money(x.lowest_cash)}</Td><Td>{money(x.purchase_spend)}</Td>
              </tr>
            ))}
          </Table>
        </div>
      </details>
    </Card>
  );
}

function StressCard({ rec }: { rec: C5Record }) {
  const s = rec.stress;
  return (
    <Card title="Stress test cited" icon={FlaskConical} actions={s && <Badge tone="violet">Simulated</Badge>}>
      {!s ? <p className="text-sm text-amber-800">The decided alternative had not been stress-tested when the record was made.</p> : (
        <>
          <p className="mb-2 text-sm text-slate-600">{s.runs} runs per scenario, seed {s.seed}.</p>
          <Table head={["Scenario", "Fill rate", "With replanning", "Contribution (mean)", "Lowest cash (worst)", "Runs below reserve"]}>
            {s.scenarios.map((x) => (
              <tr key={x.scenario}>
                <Td>{x.name}</Td><Td>{pct(x.fill_rate)}</Td><Td>{pct(x.replanned_fill_rate)}</Td>
                <Td>{money(x.profit_mean)}</Td><Td>{money(x.lowest_cash_worst)}</Td>
                <Td className={x.runs_with_breach > 0 ? "text-red-600" : ""}>{pct(x.runs_with_breach, 0)}</Td>
              </tr>
            ))}
          </Table>
        </>
      )}
    </Card>
  );
}

function Outcomes({ d }: { d: C5DecisionDetail }) {
  const done = d.outcomes.filter((o) => o.status === "succeeded" && o.result);
  return (
    <Card title="Outcome evaluations" icon={BookCheck}>
      {!done.length ? <p className="text-sm text-slate-600">No outcome has been evaluated yet{d.status === "pending_approval" ? " (the decision is not approved)" : ""}.</p> : (
        <ul className="space-y-2 text-sm">
          {done.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center gap-2">
              <Badge tone={o.kind === "SIMULATED" ? "violet" : "brand"}>{o.result!.label}</Badge>
              <b>{o.verdict?.replace(/_/g, " ").toLowerCase()}</b>
              <span className="text-slate-500">{fmtDay(o.created_at)}</span>
              <Link className="text-brand-700 hover:underline" href={`/app/outcomes?id=${d.id}`}>details</Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Caveats({ rec }: { rec: C5Record }) {
  return (
    <Card title="Assumptions and caveats" icon={AlertTriangle}>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
        {rec.assumptions.map((x, i) => <li key={i}>{x}</li>)}
      </ul>
      {rec.warnings.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-amber-800">{rec.warnings.map((x, i) => <li key={i}>{x}</li>)}</ul>
      )}
      <div className="mt-3 rounded-xl bg-slate-50 p-3">
        <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">{rec.caveats.map((x, i) => <li key={i}>{x}</li>)}</ul>
      </div>
    </Card>
  );
}
