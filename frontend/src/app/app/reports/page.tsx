"use client";

import { useEffect, useState } from "react";
import { Download, ExternalLink, FileBarChart, Lock } from "lucide-react";
import { Accent } from "@/components/brand";
import { useReport } from "@/components/decisions";
import { Alert, Badge, Button, Card, PageHeader, Select } from "@/components/ui";
import { errorMessage, type C5Decision, type ReportSpec } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function ReportsPage() {
  const { api, can } = useAuth();
  const [specs, setSpecs] = useState<ReportSpec[] | null>(null);
  const [decisions, setDecisions] = useState<C5Decision[]>([]);
  const [decisionId, setDecisionId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { run, busy, err } = useReport();
  const allowed = can("report:export");

  useEffect(() => {
    if (!allowed) return;
    (async () => {
      try {
        const [r, d] = await Promise.all([api.reports(), api.decisions(undefined, 200, 0)]);
        setSpecs(r); setDecisions(d.items);
        if (d.items[0]) setDecisionId(d.items[0].id);
      } catch (e) { setError(errorMessage(e)); }
    })();
  }, [api, allowed]);

  const ref = decisions.find((d) => d.id === decisionId)?.ref.replace(/\s+/g, "-");
  return (
    <div className="max-w-6xl space-y-6">
      <PageHeader title={<>Reports <Accent>centre</Accent></>}
        subtitle="Decision and business reports as printable HTML, CSV or JSON. Every figure comes from a stored record; exports are audited." />
      {!allowed && <Alert kind="info">Your role cannot export reports.</Alert>}
      {(error || err) && <Alert>{error ?? err}</Alert>}
      {specs && specs.some((s) => s.needs_decision) && (
        <Card>
          <div className="max-w-md">
            <Select id="rep-decision" label="Decision for the decision reports" value={decisionId} onChange={(e) => setDecisionId(e.target.value)}>
              {!decisions.length && <option value="">No decisions yet</option>}
              {decisions.map((d) => <option key={d.id} value={d.id}>{d.ref} · {d.title}</option>)}
            </Select>
          </div>
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        {specs?.map((s) => {
          const blocked = !s.allowed || (s.needs_decision && !decisionId);
          return (
            <Card key={s.key} title={s.title} icon={FileBarChart}
              actions={!s.allowed ? <Badge tone="slate"><Lock className="h-3 w-3" aria-hidden /> needs more access</Badge>
                : s.needs_decision ? <Badge tone="brand">per decision</Badge> : null}>
              <p className="text-sm text-slate-600">{s.description}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                {s.formats.map((f) => (
                  <Button key={f} variant={f === "html" ? "primary" : "secondary"} disabled={blocked || !!busy}
                    onClick={() => run(s.key, f, s.needs_decision ? decisionId : undefined,
                      s.needs_decision && ref ? `${s.key.replace(/_/g, "-")}-${ref}` : undefined)}>
                    {f === "html" ? <ExternalLink className="h-4 w-4" aria-hidden /> : <Download className="h-4 w-4" aria-hidden />}
                    {busy === `${s.key}.${f}` ? "Preparing…" : f.toUpperCase()}
                  </Button>
                ))}
              </div>
            </Card>
          );
        })}
      </div>
      <p className="text-xs text-slate-500">CSV cells that a spreadsheet would treat as a formula are prefixed with an apostrophe.
        HTML reports open in a new tab and print cleanly.</p>
    </div>
  );
}
