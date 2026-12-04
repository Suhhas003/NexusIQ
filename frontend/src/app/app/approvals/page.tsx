"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { CheckCircle2, ClipboardCheck, History, ListChecks, PencilLine, Plus, Send, Trash2, XCircle } from "lucide-react";
import { Accent } from "@/components/brand";
import { SyntheticBadge, Table, Td } from "@/components/data";
import {
  ACTION_LABEL, ALT_LABEL, DecisionList, EVENT_LABEL, EmptyState, GateList, NavLinks, StatusPill, Trail,
  deviationText, money, pct, useIdParam,
} from "@/components/decisions";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton } from "@/components/ui";
import { errorMessage, type C5DecisionDetail, type C5EventType } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function ApprovalsPage() {
  const { api, can } = useAuth();
  const [id, setId] = useIdParam("/app/approvals");
  const [d, setD] = useState<C5DecisionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  const load = useCallback(async (x: string) => {
    setError(null);
    try { setD(await api.decision(x)); } catch (e) { setError(errorMessage(e)); }
  }, [api]);
  useEffect(() => { setD(null); if (id) load(id); }, [id, load]);

  async function act(f: () => Promise<C5DecisionDetail | unknown>, msg: string) {
    setError(null); setNotice(null);
    try {
      const out = await f();
      const next = out && typeof out === "object" && "record" in out ? (out as C5DecisionDetail) : null;
      if (next && next.id !== id) setId(next.id); else if (id) await load(id);
      setNotice(msg); setReload((k) => k + 1);
      return true;
    } catch (e) { setError(errorMessage(e)); return false; }
  }

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C5</Badge>{d && <SyntheticBadge synthetic={d.is_synthetic} />}</>}
        title={<>Approval &amp; <Accent>execution</Accent></>}
        subtitle="Approve, reject or modify a plan against explicit gates; then record what was actually ordered, received and paid."
      />
      {error && <Alert>{error}</Alert>}
      {notice && <Alert kind="success">{notice}</Alert>}
      {!can("decision:approve") && <Alert kind="info">Your role can record execution but cannot approve, reject or modify decisions.</Alert>}
      <div className="grid gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
        <div className="space-y-6">
          <DecisionList title="Waiting for approval" statuses="pending_approval" selectedId={id} onOpen={setId} reloadKey={reload}
            empty="Nothing is waiting for approval." />
          <DecisionList title="Approved and in execution" statuses="approved,executing" selectedId={id} onOpen={setId} reloadKey={reload}
            empty="No approved decision is open." />
        </div>
        <div className="min-w-0 space-y-6">
          {!id ? (
            <EmptyState icon={ClipboardCheck} title="Select a decision">
              Approval is checked against hard gates (integrity, feasibility, current data, evidence, four-eyes) and warnings
              you must acknowledge. Every action is appended to a hash-chained trail.
            </EmptyState>
          ) : !d ? <Skeleton className="h-96" /> : (
            <>
              <Summary d={d} />
              {d.status === "pending_approval" && can("decision:approve") && <ApprovalCard d={d} act={act} />}
              {d.status === "pending_approval" && can("decision:approve") && <ModifyCard d={d} act={act} />}
              {(d.status === "approved" || d.status === "executing") && <ExecutionCard d={d} act={act} />}
              {d.status !== "pending_approval" && d.status !== "approved" && d.status !== "executing" && (
                <Alert kind="info">This decision is {d.status.replace("_", " ")}; no further approval or execution can be recorded.</Alert>
              )}
              <Card title="Trail" icon={History}><Trail approvals={d.approvals} events={d.execution_events} /></Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

type Act = (f: () => Promise<unknown>, msg: string) => Promise<boolean>;

function Summary({ d }: { d: C5DecisionDetail }) {
  const m = d.record.plan.metrics;
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-semibold">{d.ref}</span><StatusPill status={d.status} />
        {d.stale && <Badge tone="amber">Data changed since the plan</Badge>}
        {d.record.plan.modified && <Badge tone="violet">Modified</Badge>}
      </div>
      <p className="mt-1 font-medium text-ink">{d.title}</p>
      <p className="text-sm text-slate-600">{ALT_LABEL[d.alternative_key] ?? d.alternative_key} · {m.order_lines} order line(s) ·
        spend {money(m.purchase_spend)} · fill {pct(m.fill_rate)} · lowest cash {money(m.lowest_cash)} (reserve {money(m.cash_floor)})</p>
      <div className="mt-2"><NavLinks id={d.id} /></div>
    </Card>
  );
}

function ApprovalCard({ d, act }: { d: C5DecisionDetail; act: Act }) {
  const { api } = useAuth();
  const [comment, setComment] = useState("");
  const [ack, setAck] = useState(false);
  const s = d.gate_summary;
  return (
    <Card title="Approval gates" icon={ListChecks}
      actions={s && <Badge tone={s.can_approve ? "green" : "red"}>{s.can_approve ? "Can be approved" : "Blocked"}</Badge>}>
      {d.gates && <GateList gates={d.gates} />}
      <div className="mt-4 space-y-3 border-t border-line pt-4">
        <Field id="ap-comment" label="Comment" value={comment} onChange={(e) => setComment(e.target.value)} maxLength={4000}
          placeholder="Why you approve or reject (required to reject)" />
        {s?.needs_acknowledgement && (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-1" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            I have read the warnings above and approve with them: {s.warnings.join(", ").replace(/_/g, " ")}.
          </label>
        )}
        <div className="flex flex-wrap gap-2">
          <Button disabled={!s?.can_approve || (s.needs_acknowledgement && !ack)}
            onClick={() => act(() => api.approveDecision(d.id, { comment: comment || undefined, acknowledge_warnings: ack }), `${d.ref} approved.`)}>
            <CheckCircle2 className="h-4 w-4" aria-hidden /> Approve
          </Button>
          <Button variant="danger" disabled={comment.trim().length < 3}
            onClick={() => act(() => api.rejectDecision(d.id, comment.trim()), `${d.ref} rejected.`)}>
            <XCircle className="h-4 w-4" aria-hidden /> Reject
          </Button>
        </div>
      </div>
    </Card>
  );
}

interface Line { sku: string; day: string; qty: string }

function ModifyCard({ d, act }: { d: C5DecisionDetail; act: Act }) {
  const { api } = useAuth();
  const skus = useMemo(() => Object.keys(d.record.plan.series.inventory).sort(), [d]);
  const start = d.record.data.plan_start;
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [comment, setComment] = useState("");
  useEffect(() => {
    setLines(d.record.plan.orders.map((o) => ({ sku: o.sku, day: String(o.day), qty: String(o.qty) })));
  }, [d]);
  const dateOf = (day: string) => {
    const n = Number(day);
    if (!Number.isFinite(n)) return "";
    const t = new Date(`${start}T00:00:00Z`); t.setUTCDate(t.getUTCDate() + n);
    return t.toISOString().slice(0, 10);
  };
  function submit(e: FormEvent) {
    e.preventDefault();
    act(() => api.modifyDecision(d.id, {
      orders: lines.filter((l) => l.sku && l.qty !== "").map((l) => ({ sku: l.sku, day: Number(l.day), qty: Math.round(Number(l.qty)) })),
      comment: comment.trim(),
    }), "A new revision was created and re-checked; this one is superseded.");
  }
  return (
    <Card title="Modify the orders" icon={PencilLine}
      actions={<Button variant="secondary" onClick={() => setOpen((o) => !o)}>{open ? "Hide" : "Edit orders"}</Button>}>
      <p className="text-sm text-slate-600">Changing the orders never edits this record: it creates a new revision that the independent
        evaluator re-checks against every constraint, and this one is marked superseded.</p>
      {open && (
        <form onSubmit={submit} className="mt-3 space-y-3">
          <Table head={["Product", "Order day", "Date", "Quantity", ""]}>
            {lines.map((l, i) => (
              <tr key={i}>
                <Td>
                  <select aria-label="Product" className="rounded-lg border border-line px-2 py-1 text-sm" value={l.sku}
                    onChange={(e) => setLines(lines.map((x, k) => (k === i ? { ...x, sku: e.target.value } : x)))}>
                    {skus.map((s) => <option key={s}>{s}</option>)}
                  </select>
                </Td>
                <Td><input aria-label="Order day" type="number" min={0} className="w-20 rounded-lg border border-line px-2 py-1 text-sm" value={l.day}
                  onChange={(e) => setLines(lines.map((x, k) => (k === i ? { ...x, day: e.target.value } : x)))} /></Td>
                <Td className="text-xs text-slate-500">{dateOf(l.day)}</Td>
                <Td><input aria-label="Quantity" type="number" min={0} className="w-28 rounded-lg border border-line px-2 py-1 text-sm" value={l.qty}
                  onChange={(e) => setLines(lines.map((x, k) => (k === i ? { ...x, qty: e.target.value } : x)))} /></Td>
                <Td><button type="button" aria-label="Remove line" className="text-slate-400 hover:text-red-600"
                  onClick={() => setLines(lines.filter((_, k) => k !== i))}><Trash2 className="h-4 w-4" /></button></Td>
              </tr>
            ))}
          </Table>
          <Button type="button" variant="ghost" onClick={() => setLines([...lines, { sku: skus[0] ?? "", day: "0", qty: "0" }])}>
            <Plus className="h-4 w-4" aria-hidden /> Add line
          </Button>
          <Field id="mod-comment" label="Reason for the change (required)" value={comment} onChange={(e) => setComment(e.target.value)} />
          <Button type="submit" disabled={comment.trim().length < 3}><Send className="h-4 w-4" aria-hidden /> Create revision</Button>
        </form>
      )}
    </Card>
  );
}

const EVENTS_FOR: Record<string, C5EventType[]> = {
  place_purchase_order: ["order_placed", "order_received", "action_skipped"],
  pay_supplier: ["payment_made", "action_skipped"],
};

function ExecutionCard({ d, act }: { d: C5DecisionDetail; act: Act }) {
  const { api, can } = useAuth();
  const actions = d.record.plan.actions.filter((a) => EVENTS_FOR[a.action]);
  const [seq, setSeq] = useState<string>(String(actions[0]?.seq ?? ""));
  const a = actions.find((x) => String(x.seq) === seq) ?? null;
  const [type, setType] = useState<C5EventType>("order_placed");
  const [date, setDate] = useState("");
  const [qty, setQty] = useState("");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [closing, setClosing] = useState("");
  const types = type === "note" ? (["note"] as C5EventType[]) : a ? EVENTS_FOR[a.action] : [];
  useEffect(() => {
    if (!a) return;
    if (!EVENTS_FOR[a.action].includes(type) && type !== "note") setType(EVENTS_FOR[a.action][0]);
    setDate((type === "order_received" ? a.arrival_date : a.date) ?? "");
    setQty(type === "payment_made" || type === "action_skipped" ? "" : String(a.qty));
    setAmount(type === "order_placed" || type === "payment_made" ? String(Math.round(a.amount)) : "");
  }, [a, type]);
  const status = new Map((d.executed?.status ?? []).map((s) => [s.seq, s]));
  const events = d.execution_events;

  function submit(e: FormEvent) {
    e.preventDefault();
    act(() => api.recordExecution(d.id, {
      event_type: type, action_seq: type === "note" ? null : Number(seq), event_date: date,
      quantity: qty === "" ? null : Number(qty), amount: amount === "" ? null : Number(amount), note: note || null,
    }), `${EVENT_LABEL[type]} recorded.`).then((ok) => { if (ok) setNote(""); });
  }
  return (
    <Card title="Execution" icon={ClipboardCheck}>
      <Table head={["#", "Planned", "Action", "Product", "Qty", "Amount", "Recorded"]}>
        {actions.map((x) => {
          const mine = events.filter((e) => e.action_seq === x.seq);
          const st = status.get(x.seq);
          return (
            <tr key={x.seq}>
              <Td>{x.seq}</Td><Td>{x.date}</Td><Td>{ACTION_LABEL[x.action]}</Td><Td>{x.sku}</Td>
              <Td className="text-right">{x.qty}</Td><Td className="text-right">{money(x.amount)}</Td>
              <Td className="whitespace-normal text-xs">
                {mine.length ? mine.map((e) => <div key={e.seq}><b>{EVENT_LABEL[e.event_type]}</b> {e.event_date} — {deviationText(e)}</div>)
                  : <span className="text-slate-400">{st?.status === "assumed_as_planned" ? "not yet recorded" : "—"}</span>}
              </Td>
            </tr>
          );
        })}
      </Table>
      {can("decision:create") && (
        <form onSubmit={submit} className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-3">
          <Select id="ex-type" label="Event" value={type} onChange={(e) => setType(e.target.value as C5EventType)}>
            {[...types, ...(types.includes("note") ? [] : ["note" as C5EventType])].map((t) => <option key={t} value={t}>{EVENT_LABEL[t]}</option>)}
          </Select>
          {type !== "note" && (
            <Select id="ex-action" label="Action" value={seq} onChange={(e) => setSeq(e.target.value)}>
              {actions.map((x) => <option key={x.seq} value={x.seq}>#{x.seq} {ACTION_LABEL[x.action]} {x.sku} ({x.date})</option>)}
            </Select>
          )}
          <Field id="ex-date" label="Date" type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
          {(type === "order_placed" || type === "order_received") && (
            <Field id="ex-qty" label={type === "order_received" ? "Quantity received" : "Quantity ordered"} type="number" min={0} value={qty} onChange={(e) => setQty(e.target.value)} />
          )}
          {(type === "order_placed" || type === "payment_made") && (
            <Field id="ex-amount" label="Amount" type="number" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} />
          )}
          <Field id="ex-note" label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex items-end"><Button type="submit" disabled={!date}>Record</Button></div>
        </form>
      )}
      {can("decision:approve") && (
        <div className="mt-4 flex flex-wrap items-end gap-2 border-t border-line pt-4">
          <div className="min-w-64 flex-1"><Field id="close-comment" label="Close the decision" placeholder="Closing comment"
            value={closing} onChange={(e) => setClosing(e.target.value)} /></div>
          <Button variant="secondary" disabled={closing.trim().length < 3}
            onClick={() => act(() => api.closeDecision(d.id, closing.trim()), `${d.ref} closed.`)}>Close decision</Button>
        </div>
      )}
    </Card>
  );
}
