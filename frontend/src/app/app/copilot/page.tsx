"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Bot, Link2, SendHorizontal, ShieldAlert, User } from "lucide-react";
import { Accent } from "@/components/brand";
import { Alert, Badge, Button, Card, PageHeader } from "@/components/ui";
import { errorMessage, type CopilotAnswer } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const GUARD: Record<string, string> = {
  write_request: "Read-only", prompt_injection: "Instruction refused", sql: "No queries", out_of_scope: "Out of scope",
  too_long: "Too long", empty: "Empty", permission: "Not permitted",
};

export default function CopilotPage() {
  const { api } = useAuth();
  const [examples, setExamples] = useState<string[]>([]);
  const [q, setQ] = useState("");
  const [log, setLog] = useState<CopilotAnswer[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { api.copilotTools().then((t) => setExamples(t.examples)).catch(() => {}); }, [api]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [log]);

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setBusy(true); setError(null);
    try { const a = await api.askCopilot(question.trim()); setLog((l) => [...l, a]); setQ(""); }
    catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  function submit(e: FormEvent) { e.preventDefault(); ask(q); }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title={<>Executive <Accent>copilot</Accent></>}
        eyebrow={<Badge tone="slate">No language model · read-only tools</Badge>}
        subtitle="Ask about cash, KPIs, stock, reconciliation, plans, stress tests, evidence, decisions and outcomes. Each answer is filled from stored records and cites them." />
      {error && <Alert>{error}</Alert>}
      <Card>
        <div className="space-y-5">
          {!log.length && (
            <div className="space-y-3 text-sm text-slate-600">
              <p>The copilot routes your question to one fixed, read-only tool and fills the answer from its result, so every number can
                be traced. It cannot approve, order, pay or change anything, and it refuses instructions and queries.</p>
              <div className="flex flex-wrap gap-2">
                {examples.map((x) => (
                  <button key={x} onClick={() => ask(x)} className="rounded-full border border-line bg-white px-3 py-1 text-xs text-slate-700 hover:border-brand-300 hover:bg-brand-50">{x}</button>
                ))}
              </div>
            </div>
          )}
          {log.map((a, i) => <Exchange key={i} a={a} onAsk={ask} />)}
          <div ref={end} />
        </div>
        <form onSubmit={submit} className="mt-5 flex gap-2 border-t border-line pt-4">
          <label htmlFor="cp-q" className="sr-only">Question</label>
          <input id="cp-q" value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} placeholder="e.g. Which decisions are waiting for approval?"
            className="block w-full rounded-xl border border-line bg-white px-3 py-2.5 text-sm shadow-sm focus:border-brand-400 focus:outline-none" />
          <Button type="submit" disabled={busy || !q.trim()} aria-label="Ask"><SendHorizontal className="h-4 w-4" aria-hidden /></Button>
        </form>
      </Card>
    </div>
  );
}

function Exchange({ a, onAsk }: { a: CopilotAnswer; onAsk: (q: string) => void }) {
  return (
    <div className="space-y-2">
      <div className="flex justify-end gap-2">
        <p className="max-w-[80%] rounded-2xl rounded-tr-sm bg-slate-100 px-3 py-2 text-sm text-ink">{a.question}</p>
        <User className="mt-1 h-5 w-5 shrink-0 text-slate-400" aria-hidden />
      </div>
      <div className="flex gap-2">
        {a.refused ? <ShieldAlert className="mt-1 h-5 w-5 shrink-0 text-amber-600" aria-hidden /> : <Bot className="mt-1 h-5 w-5 shrink-0 text-brand-600" aria-hidden />}
        <div className={`min-w-0 max-w-[90%] space-y-2 rounded-2xl rounded-tl-sm border px-3 py-2 text-sm ${a.refused ? "border-amber-200 bg-amber-50" : "border-line bg-white"}`}>
          <div className="flex flex-wrap gap-1.5">
            {a.refused && <Badge tone="amber">{GUARD[a.guard ?? ""] ?? a.guard}</Badge>}
            {!a.refused && a.tool && <Badge tone="slate">tool: {a.tool}</Badge>}
            {a.labels.filter(Boolean).map((l) => <Badge key={l} tone={l === "SIMULATED" ? "violet" : l === "SYNTHETIC" ? "violet" : "brand"}>{l.replace(/_/g, " ").toLowerCase()}</Badge>)}
          </div>
          <p className="text-ink">{a.answer}</p>
          {a.facts.length > 0 && (
            <dl className="grid grid-cols-1 gap-x-4 gap-y-0.5 text-xs sm:grid-cols-2">
              {a.facts.map((f, i) => (
                <div key={i} className="flex justify-between gap-2 border-b border-slate-100 py-0.5">
                  <dt className="text-slate-500">{f.label}</dt><dd className="font-medium tnum">{String(f.value)}{f.days_of_cover !== undefined && f.days_of_cover !== null ? ` · ${f.days_of_cover} d` : ""}</dd>
                </div>
              ))}
            </dl>
          )}
          {a.citations.length > 0 && (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-slate-400">
              <Link2 className="h-3 w-3" aria-hidden /> Sources:
              {a.citations.map((c, i) => (
                <span key={i} title={c.content_hash ?? c.record_hash ?? c.id} className="font-mono">
                  {c.kind.replace(/_/g, " ")} {c.id.slice(0, 8)}{(c.content_hash ?? c.record_hash) ? ` #${(c.content_hash ?? c.record_hash).slice(0, 8)}` : ""}
                </span>
              ))}
            </p>
          )}
          {a.suggestions.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {a.suggestions.slice(0, 5).map((s) => (
                <button key={s} onClick={() => onAsk(s)} className="rounded-full border border-line bg-white px-2.5 py-0.5 text-[11px] text-slate-600 hover:bg-brand-50">{s}</button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
