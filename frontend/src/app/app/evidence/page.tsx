"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import {
  AlertTriangle, CheckCircle2, Eye, ChevronDown, CircleSlash, ClipboardCheck, FileClock, Hash, Inbox, ListChecks,
  RefreshCw, Scale, Send, ShieldQuestion, Sigma, XCircle,
} from "lucide-react";
import { Accent } from "@/components/brand";
import { fmtMoney, fmtNum } from "@/components/chart";
import { SyntheticBadge, Table, Td, fmtDate } from "@/components/data";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton, type Tone } from "@/components/ui";
import {
  errorMessage, type DecisionRequest, type DecisionRequestDetail, type DecisionType, type EvidenceContent,
  type EvidenceItem, type Readiness, type RecommendedAction,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

const READINESS_TONE: Record<Readiness, Tone> = { READY: "green", CONDITIONAL: "amber", INSUFFICIENT: "red" };
const ACTION_COPY: Record<RecommendedAction, { label: string; tone: Tone; text: string }> = {
  PROCEED: { label: "Proceed", tone: "green", text: "Evidence meets every gate. The decision can go to planning." },
  REQUEST_INFORMATION: { label: "Request information", tone: "amber",
    text: "Missing or weak evidence is worth getting before deciding." },
  CONSERVATIVE_ALTERNATIVES: { label: "Conservative alternatives", tone: "amber",
    text: "Evidence has warnings that are not worth the cost to resolve. Compare the cautious options below." },
  ABSTAIN: { label: "Abstain", tone: "red", text: "Evidence cannot be completed in time. Do not decide on this data." },
};
const STATUS_ICON = { PASS: CheckCircle2, WARN: AlertTriangle, FAIL: XCircle } as const;
const STATUS_COLOR = { PASS: "text-brand-600", WARN: "text-amber-500", FAIL: "text-red-500" } as const;
const KIND_TONE: Record<string, Tone> = { declared: "slate", derived: "brand", submitted: "violet", computed: "amber" };

const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

export default function EvidencePage() {
  const { api, can } = useAuth();
  const canCreate = can("decision:create");
  const [types, setTypes] = useState<DecisionType[] | null>(null);
  const [list, setList] = useState<DecisionRequest[] | null>(null);
  const [selected, setSelected] = useState<DecisionRequestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<EvidenceContent | null>(null);

  const loadList = useCallback(async () => {
    try { setList((await api.decisionRequests(50, 0)).items); } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  const open = useCallback(async (id: string) => {
    setError(null);
    try {
      setSelected(await api.decisionRequest(id));
      setPreview(null);
      window.history.replaceState(null, "", `/app/evidence?id=${id}`);
    } catch (e) { setError(errorMessage(e)); }
  }, [api]);

  useEffect(() => {
    api.decisionTypes().then(setTypes).catch((e) => setError(errorMessage(e)));
    loadList();
    const id = new URLSearchParams(window.location.search).get("id");
    if (id) open(id);
  }, [api, loadList, open]);

  async function runPreview(kind: string, sku: string, asOf?: string) {
    setBusy(true); setError(null);
    try {
      setPreview(await api.readiness(kind, sku, asOf));
      setSelected(null);
      window.history.replaceState(null, "", "/app/evidence");
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }

  async function act(fn: () => Promise<DecisionRequestDetail>) {
    setBusy(true); setError(null); setPreview(null);
    try {
      const d = await fn();
      setSelected(d);
      window.history.replaceState(null, "", `/app/evidence?id=${d.id}`);
      await loadList();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }

  const latest = selected?.snapshots[selected.snapshots.length - 1]?.content ?? preview;
  const type = types?.find((t) => t.key === selected?.decision_type);

  return (
    <div className="max-w-7xl space-y-6">
      <PageHeader
        eyebrow={<><Badge tone="brand">C2</Badge>{latest && <SyntheticBadge synthetic={latest.is_synthetic} />}</>}
        title={<>Decision evidence <Accent>readiness</Accent></>}
        subtitle="Is the evidence good enough to decide? Gates, provenance and the value of getting more information."
      />
      {error && <Alert>{error}</Alert>}

      <div className="grid gap-6 lg:grid-cols-[320px_1fr]">
        <div className="space-y-6">
          {types && <NewRequest types={types} busy={busy} canCreate={canCreate} onPreview={runPreview}
            onCreate={(body) => act(() => api.createDecisionRequest(body))} />}
          <RequestList list={list} selectedId={selected?.id} onOpen={open} />
        </div>

        <div className="min-w-0 space-y-6">
          {!selected && preview ? (
            <>
              <Alert kind="info">Preview only: this evaluation was not saved and has no snapshot. Create a request to keep a
                hashed record and submit missing evidence.</Alert>
              <Verdict c={preview} context={{ type: preview.decision_type, sku: preview.scope.sku }} busy={busy} />
              {preview.requests.length > 0 && <Requests c={preview} />}
              <Checklist items={preview.items} />
              {preview.model && <VoiSection c={preview} />}
            </>
          ) : !selected ? (
            <Card>
              <div className="flex flex-col items-center gap-2 py-12 text-center text-slate-500">
                <ShieldQuestion className="h-10 w-10 text-brand-400" aria-hidden />
                <p className="font-medium text-ink">No decision selected</p>
                <p className="max-w-sm text-sm">Create a request or open one from the list. Every evaluation is saved as an
                  immutable, hashed snapshot.</p>
              </div>
            </Card>
          ) : latest ? (
            <>
              <Verdict c={latest} busy={busy}
                context={{ type: selected.decision_type, sku: selected.scope.sku, question: selected.question, stale: selected.stale }}
                onReevaluate={canCreate ? () => act(() => api.reevaluateDecision(selected.id)) : undefined} />
              {latest.requests.length > 0 && (
                <Requests c={latest}>
                  {canCreate && type && <Submit c={latest} type={type} busy={busy}
                    onSubmit={(body) => act(() => api.submitEvidence(selected.id, body))} />}
                </Requests>
              )}
              <Checklist items={latest.items} />
              {latest.model && <VoiSection c={latest} />}
              <History req={selected} />
            </>
          ) : <Skeleton className="h-64" />}
        </div>
      </div>
    </div>
  );
}

function NewRequest({ types, busy, canCreate, onCreate, onPreview }: {
  types: DecisionType[]; busy: boolean; canCreate: boolean;
  onCreate: (b: { decision_type: string; sku: string; question?: string; as_of?: string }) => void;
  onPreview: (kind: string, sku: string, asOf?: string) => void;
}) {
  const { api } = useAuth();
  const [kind, setKind] = useState(types[0]?.key ?? "");
  const [sku, setSku] = useState("");
  const [asOf, setAsOf] = useState("");
  const [question, setQuestion] = useState("");
  const [skus, setSkus] = useState<string[]>([]);

  useEffect(() => {
    const t = setTimeout(() => {
      api.graphSearch(sku.trim() || "SKU")
        .then((n) => setSkus(n.filter((x) => x.type === "product").map((x) => x.key)))
        .catch(() => setSkus([]));
    }, 200);
    return () => clearTimeout(t);
  }, [api, sku]);

  function submit(e: FormEvent) {
    e.preventDefault();
    onCreate({ decision_type: kind, sku: sku.trim(), question: question.trim() || undefined, as_of: asOf || undefined });
  }

  const desc = types.find((t) => t.key === kind)?.description;
  return (
    <Card title={canCreate ? "New decision" : "Check readiness"} icon={ClipboardCheck}>
      <form onSubmit={submit} className="space-y-3">
        <Select id="ev-type" label="Decision type" value={kind} onChange={(e) => setKind(e.target.value)}>
          {types.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </Select>
        {desc && <p className="text-xs text-slate-500">{desc}</p>}
        <Field id="ev-sku" label="Product (SKU)" required value={sku} list="ev-skus" placeholder="e.g. SKU-A"
          onChange={(e) => setSku(e.target.value)} />
        <datalist id="ev-skus">{skus.map((s) => <option key={s} value={s} />)}</datalist>
        <Field id="ev-asof" label="As of (optional)" type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        <Field id="ev-q" label="Question (optional)" value={question} maxLength={500}
          placeholder="Should we reorder this week?" onChange={(e) => setQuestion(e.target.value)} />
        <p className="text-xs text-slate-500">Leave the date empty to use the latest stock snapshot in your data.</p>
        {canCreate && (
          <Button type="submit" className="w-full" disabled={busy || !sku.trim()}>
            <Scale className="h-4 w-4" aria-hidden /> {busy ? "Evaluating…" : "Create request & evaluate"}
          </Button>
        )}
        <Button type="button" variant="secondary" className="w-full" disabled={busy || !sku.trim()}
          onClick={() => onPreview(kind, sku.trim(), asOf || undefined)}>
          <Eye className="h-4 w-4" aria-hidden /> Preview without saving
        </Button>
      </form>
    </Card>
  );
}

function RequestList({ list, selectedId, onOpen }: {
  list: DecisionRequest[] | null; selectedId?: string; onOpen: (id: string) => void;
}) {
  return (
    <Card title="Decision requests" icon={Inbox}>
      {!list ? <Skeleton className="h-32" /> : list.length === 0 ? (
        <p className="text-sm text-slate-500">No requests yet.</p>
      ) : (
        <ul className="-mx-2 max-h-[420px] space-y-1 overflow-y-auto">
          {list.map((r) => (
            <li key={r.id}>
              <button onClick={() => onOpen(r.id)}
                className={`w-full rounded-xl px-2.5 py-2 text-left transition-colors ${
                  r.id === selectedId ? "bg-brand-50 ring-1 ring-brand-200" : "hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">{r.scope.sku}</span>
                  {r.readiness_status && <Badge tone={READINESS_TONE[r.readiness_status]}>{r.readiness_status}</Badge>}
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  {r.decision_type.replace(/_/g, " ")} · as of {r.as_of} · {r.evaluations} eval{r.evaluations === 1 ? "" : "s"}
                  {r.stale && <span className="text-amber-700"> · data changed</span>}
                </p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Verdict({ c, context, busy, onReevaluate }: {
  c: EvidenceContent; busy: boolean; onReevaluate?: () => void;
  context: { type: string; sku: string; question?: string | null; stale?: boolean };
}) {
  const a = ACTION_COPY[c.recommended_action];
  const m = c.metrics;
  return (
    <section className="card relative overflow-hidden p-6 animate-rise">
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-brand-200/40 blur-3xl" aria-hidden />
      <div className="relative flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-sm text-slate-500">
            {context.type.replace(/_/g, " ")} · <span className="font-medium text-ink">{context.sku}</span> · as of {c.as_of}
          </p>
          {context.question && <p className="mt-1 text-[15px] text-ink">“{context.question}”</p>}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Badge tone={READINESS_TONE[c.readiness_status]}>{c.readiness_status}</Badge>
            <span className="text-slate-400">→</span>
            <Badge tone={a.tone}>{a.label}</Badge>
          </div>
          <p className="mt-2 max-w-xl text-sm text-slate-600">{a.text}</p>
        </div>
        <div className="flex flex-col items-end gap-2">
          {onReevaluate && (
            <Button variant="secondary" onClick={onReevaluate} disabled={busy}>
              <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} aria-hidden /> Re-evaluate
            </Button>
          )}
          {context.stale && <Badge tone="amber">Data changed since last evaluation</Badge>}
        </div>
      </div>
      <div className="relative mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Metric label="Completeness" value={`${m.completeness_pct.toFixed(0)}%`} />
        <Metric label="Passed" value={m.passed} tone="text-brand-700" />
        <Metric label="Warnings" value={m.warnings} tone={m.warnings ? "text-amber-600" : undefined} />
        <Metric label="Failed (hard)" value={`${m.failed} (${m.hard_failed})`} tone={m.failed ? "text-red-600" : undefined} />
      </div>
      {c.reasons.length > 0 && (
        <ul className="relative mt-4 space-y-1 text-sm text-slate-600">
          {c.reasons.map((r, i) => <li key={i} className="flex gap-2"><span className="text-brand-500">•</span>{r}</li>)}
        </ul>
      )}
    </section>
  );
}

const Metric = ({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) => (
  <div className="rounded-xl border border-line bg-white/80 px-3.5 py-2.5">
    <p className="text-xs text-slate-500">{label}</p>
    <p className={`mt-0.5 text-xl font-semibold tracking-tight tnum ${tone ?? "text-ink"}`}>{value}</p>
  </div>
);

function Requests({ c, children }: { c: EvidenceContent; children?: ReactNode }) {
  return (
    <Card title="Information requests" icon={Send}>
      <Table head={["Evidence", "How to get it", "Cost", "Days", "Value of information", "Net value", "Required"]}>
        {c.requests.map((r) => (
          <tr key={r.key}>
            <Td className="font-medium">{r.label}</Td>
            <Td className="whitespace-normal text-slate-600">{r.action}</Td>
            <Td>{fmtMoney(r.cost)}</Td>
            <Td>{r.days}</Td>
            <Td>{r.voi === null ? <span className="text-slate-400">not modelled</span> : fmtMoney(r.voi)}</Td>
            <Td className={r.net_voi !== null && r.net_voi > 0 ? "text-brand-700" : ""}>
              {r.net_voi === null ? "—" : fmtMoney(r.net_voi)}
            </Td>
            <Td>{r.required ? <Badge tone="red">hard gate</Badge> : <Badge>optional</Badge>}</Td>
          </tr>
        ))}
      </Table>
      {children}
    </Card>
  );
}

function Submit({ c, type, busy, onSubmit }: {
  c: EvidenceContent; type: DecisionType; busy: boolean;
  onSubmit: (b: { item_key: string; value: number; note?: string }) => void;
}) {
  const wanted = new Set(c.requests.map((r) => r.key));
  const fields = Object.entries(type.submittable).filter(([, s]) => wanted.has(s.item));
  const [key, setKey] = useState(fields[0]?.[0] ?? "");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => { if (!fields.some(([k]) => k === key)) setKey(fields[0]?.[0] ?? ""); }, [fields, key]);
  const spec = type.submittable[key];

  function submit(e: FormEvent) {
    e.preventDefault();
    const v = Number(value);
    if (!Number.isFinite(v)) return;
    onSubmit({ item_key: key, value: v, note: note.trim() || undefined });
    setValue(""); setNote("");
  }

  return (
    <>
      {fields.length > 0 && (
        <form onSubmit={submit} className="mt-4 grid gap-3 sm:grid-cols-[1fr_160px_1fr_auto] sm:items-end">
          <Select id="sub-key" label="Submit a value" value={key} onChange={(e) => setKey(e.target.value)}>
            {fields.map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
          </Select>
          <Field id="sub-val" label="Value" type="number" step="any" required value={value}
            min={spec?.min} max={spec?.max} onChange={(e) => setValue(e.target.value)} />
          <Field id="sub-note" label="Source note" value={note} maxLength={500} placeholder="e.g. counted on shelf today"
            onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" disabled={busy || value === ""}>Submit &amp; re-evaluate</Button>
        </form>
      )}
      <p className="mt-3 text-xs text-slate-500">
        Submitted values apply to this request only. They are labelled “submitted” and never overwrite your source data.
      </p>
    </>
  );
}

function Checklist({ items }: { items: EvidenceItem[] }) {
  return (
    <Card title="Evidence checklist" icon={ListChecks}>
      <ul className="divide-y divide-slate-100">
        {items.map((it) => <ChecklistRow key={it.key} it={it} />)}
      </ul>
    </Card>
  );
}

function ChecklistRow({ it }: { it: EvidenceItem }) {
  const [open, setOpen] = useState(false);
  const Icon = STATUS_ICON[it.status];
  return (
    <li className="py-2.5">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open}
        className="flex w-full items-start gap-3 rounded-lg text-left">
        <Icon className={`mt-0.5 h-[18px] w-[18px] shrink-0 ${STATUS_COLOR[it.status]}`} aria-label={it.status} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-ink">{it.label}</span>
            {it.hard ? <Badge tone="slate">hard</Badge> : <Badge tone="slate">soft</Badge>}
            <span className="text-xs text-slate-400">{it.dimension}</span>
          </div>
          <p className="mt-0.5 text-sm text-slate-600">{it.message}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2 text-sm tnum">
          {it.display && <span className="font-medium text-ink">{it.display}</span>}
          {it.age_days !== null && <span className="text-xs text-slate-400">{it.age_days}d old</span>}
          <ChevronDown className={`h-4 w-4 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
        </div>
      </button>
      {open && (
        <div className="ml-[30px] mt-2 space-y-1.5 rounded-xl bg-slate-50 px-3 py-2.5 text-xs text-slate-600 animate-fade">
          {it.basis && <p><span className="font-medium text-slate-700">Basis:</span> {it.basis}</p>}
          {it.sources.length === 0 ? <p className="text-slate-400">No source found.</p> : it.sources.map((s, i) => (
            <p key={i} className="flex flex-wrap items-center gap-1.5">
              <Badge tone={KIND_TONE[s.kind] ?? "slate"}>{s.kind}</Badge>
              <span>{s.detail}</span>
              {s.dataset_version_id && <code className="text-[11px] text-slate-500">version {s.dataset_version_id.slice(0, 8)}</code>}
              {s.rows.length > 0 && <span className="text-slate-400">rows {s.rows.slice(0, 8).join(", ")}{s.rows.length > 8 ? "…" : ""}</span>}
            </p>
          ))}
          {it.acquisition && (
            <p><span className="font-medium text-slate-700">To improve:</span> {it.acquisition.action} ·
              {" "}{fmtMoney(it.acquisition.cost)} · {it.acquisition.days} day{it.acquisition.days === 1 ? "" : "s"}</p>
          )}
        </div>
      )}
    </li>
  );
}

function VoiSection({ c }: { c: EvidenceContent }) {
  const m = c.model!;
  const best = useMemo(() => m.alternatives?.[0], [m]);
  if (!m.model_ran) {
    return (
      <Card title="Value of information" icon={Sigma}>
        <div className="flex items-start gap-2 text-sm text-slate-600">
          <CircleSlash className="mt-0.5 h-4 w-4 text-slate-400" aria-hidden />
          <span>Model not run: {m.reason}</span>
        </div>
      </Card>
    );
  }
  return (
    <>
      <Card title="Value of information" icon={Sigma}
        actions={<><Badge tone="amber">Predictive simulation</Badge><SyntheticBadge synthetic={!!c.is_synthetic} /></>}>
        <p className="mb-3 text-sm text-slate-600">
          How much better the order decision would be, on average, if this uncertain input were known before ordering.
          Expected utility of deciding now: <span className="font-medium text-ink tnum">{fmtMoney(m.expected_utility_now ?? 0)}</span>.
        </p>
        <Table head={["Uncertain input", "Basis", "Plausible range", "VOI", "Cost", "Net", "Changes order?"]}
          empty={!m.voi?.length}>
          {m.voi?.map((v) => (
            <tr key={v.key}>
              <Td className="font-medium">{v.label}</Td>
              <Td className="whitespace-normal text-slate-600">{v.basis}</Td>
              <Td>{fmtNum(v.prior.min)} – {fmtNum(v.prior.max)}</Td>
              <Td>{fmtMoney(v.voi)}</Td>
              <Td>{fmtMoney(v.cost)}</Td>
              <Td className={v.net_voi > 0 ? "font-medium text-brand-700" : "text-slate-500"}>{fmtMoney(v.net_voi)}</Td>
              <Td>{v.decision_varies ? `yes (${v.order_range[0]}–${v.order_range[1]})` : "no"}</Td>
            </tr>
          ))}
        </Table>
        {m.joint_voi && (
          <p className="mt-2 text-xs text-slate-500">Resolving all of them together: {fmtMoney(m.joint_voi.voi)} for {fmtMoney(m.joint_voi.cost)}.</p>
        )}
      </Card>

      {m.alternatives && m.alternatives.length > 0 && (
        <Card title="Order alternatives" icon={Scale}>
          <div className="grid gap-3 md:grid-cols-3">
            {m.alternatives.map((a) => (
              <div key={a.name} className={`rounded-2xl border p-4 ${a === best ? "border-brand-200 bg-brand-50/50" : "border-line bg-white"}`}>
                <p className="text-sm font-medium text-ink">{a.name}</p>
                <p className="mt-1 text-2xl font-semibold tracking-tight tnum text-ink">{fmtNum(a.order_qty)} <span className="text-sm font-normal text-slate-500">units</span></p>
                <p className="text-xs text-slate-500 tnum">
                  {a.order_qty === 0 ? "No order needed now: current stock covers the horizon best" : fmtMoney(a.order_value)}
                </p>
                <dl className="mt-3 space-y-1 text-xs tnum">
                  <Row k="Expected utility" v={fmtMoney(a.expected_utility)} />
                  <Row k="Worst 10% utility" v={fmtMoney(a.p10_utility)} />
                  <Row k="Stock-out chance" v={pct(a.stockout_prob)} />
                  <Row k="Expected units short" v={fmtNum(a.expected_units_short.toFixed(1))} />
                  <Row k="Cash-reserve breach" v={pct(a.cash_breach_prob)} />
                  <Row k="Expected end stock" v={fmtNum(a.expected_end_stock.toFixed(0))} />
                </dl>
              </div>
            ))}
          </div>
          <details className="mt-4 text-xs text-slate-600">
            <summary className="cursor-pointer font-medium text-slate-700">Model assumptions ({m.assumptions.length})</summary>
            <ul className="mt-2 list-disc space-y-1 pl-5">{m.assumptions.map((s, i) => <li key={i}>{s}</li>)}</ul>
            {m.parameters && (
              <p className="mt-2 text-slate-500">
                {m.model_version} · horizon {m.parameters.horizon_days} days · {m.parameters.samples} samples · seed {m.parameters.seed}
              </p>
            )}
          </details>
        </Card>
      )}
    </>
  );
}

const Row = ({ k, v }: { k: string; v: string }) => (
  <div className="flex justify-between gap-2"><dt className="text-slate-500">{k}</dt><dd className="text-ink">{v}</dd></div>
);

function History({ req }: { req: DecisionRequestDetail }) {
  return (
    <Card title="Snapshot history" icon={FileClock}>
      <ol className="relative space-y-3 border-l border-line pl-5">
        {[...req.snapshots].reverse().map((s) => (
          <li key={s.id} className="relative">
            <span className="absolute -left-[25px] top-1.5 h-2.5 w-2.5 rounded-full bg-brand-400 ring-4 ring-white" aria-hidden />
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium text-ink">#{s.seq}</span>
              <Badge tone={READINESS_TONE[s.readiness_status]}>{s.readiness_status}</Badge>
              <span className="text-slate-600">{ACTION_COPY[s.recommended_action].label}</span>
              <span className="text-xs text-slate-400">{fmtDate(s.created_at)}</span>
            </div>
            <p className="mt-0.5 flex items-center gap-1 font-mono text-[11px] text-slate-500" title={s.content_hash}>
              <Hash className="h-3 w-3" aria-hidden /> sha256 {s.content_hash.slice(0, 16)}… · data {s.data_fingerprint.slice(0, 10)} · {s.model_version}
            </p>
          </li>
        ))}
      </ol>
      {req.submissions.length > 0 && (
        <div className="mt-4">
          <p className="mb-2 text-sm font-medium text-ink">Submitted evidence</p>
          <Table head={["Field", "Value", "Note", "When"]}>
            {req.submissions.map((s) => (
              <tr key={s.id}>
                <Td>{s.item_key.replace(/_/g, " ")}</Td>
                <Td>{fmtNum(s.value)}</Td>
                <Td className="whitespace-normal text-slate-600">{s.note ?? "—"}</Td>
                <Td>{fmtDate(s.created_at)}</Td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </Card>
  );
}
