import type { ReactNode } from "react";
import { Badge, Button, type Tone } from "@/components/ui";
import type { DataMix, Page, RowIssue } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const STATUS_TONE: Record<string, Tone> = {
  uploaded: "amber", validated: "brand", committing: "amber", committed: "green", failed: "red",
  accepted: "green", rejected: "red", pending: "slate",
  queued: "slate", running: "amber", succeeded: "green",
  error: "red", warning: "amber",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "slate"}>{status}</Badge>;
}

/**
 * The label for a synthetic flag, given the organization's data mix. In an organization whose sales are real and whose
 * finance side was rebuilt under assumptions, "Synthetic data" would undersell the real sales, so results say
 * "Real sales + rebuilt finance" and a rebuilt dataset says "Rebuilt (assumed)".
 */
export function syntheticLabel(mix: DataMix | null | undefined, scope: "result" | "dataset" = "result"):
  { text: string; tone: Tone; title?: string } {
  if (mix?.label === "real_sales_rebuilt_finance") {
    return scope === "dataset"
      ? { text: "Rebuilt (assumed)", tone: "amber", title: "Reconstructed from the real sales under stated assumptions; not the real firm's records." }
      : { text: mix.text, tone: "amber", title: mix.detail ?? undefined };
  }
  if (mix?.label === "mixed") return { text: mix.text, tone: "violet", title: mix.detail ?? undefined };
  return { text: "Synthetic data", tone: "violet", title: mix?.detail ?? undefined };
}

export function SyntheticBadge({ synthetic, scope = "result" }: { synthetic: boolean; scope?: "result" | "dataset" }) {
  const { currentOrg } = useAuth();
  if (!synthetic) return null;
  const l = syntheticLabel(currentOrg?.data_mix, scope);
  return <Badge tone={l.tone} title={l.title}>{l.text}</Badge>;
}

export const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "—");
export const fmtBytes = (n: number) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);

/** Render a backend value verbatim (numbers arrive as strings so precision is never lost in the UI). */
export function cell(v: unknown): ReactNode {
  if (v === null || v === undefined || v === "") return <span className="text-slate-400">—</span>;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "object") return <code className="text-xs">{JSON.stringify(v)}</code>;
  return String(v);
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: boolean }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line">
      <table className="min-w-full divide-y divide-line text-sm tnum">
        <thead className="bg-slate-50/70">
          <tr>
            {head.map((h, i) => (
              <th key={i} scope="col" className="whitespace-nowrap px-3 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-slate-500">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white [&>tr]:transition-colors [&>tr:hover]:bg-brand-50/40">
          {empty ? (
            <tr><td colSpan={head.length} className="px-3 py-4 text-center text-slate-500">No rows.</td></tr>
          ) : children}
        </tbody>
      </table>
    </div>
  );
}

export const Td = ({ children, className = "" }: { children: ReactNode; className?: string }) => (
  <td className={`whitespace-nowrap px-3 py-2 align-top ${className}`}>{children}</td>
);

export function Pager<T>({ page, onPage }: { page: Page<T>; onPage: (offset: number) => void }) {
  const end = Math.min(page.offset + page.items.length, page.total);
  return (
    <div className="mt-2 flex items-center justify-between text-sm text-slate-600">
      <span>{page.total === 0 ? "0 rows" : `${page.offset + 1}–${end} of ${page.total}`}</span>
      <div className="flex gap-2">
        <Button variant="secondary" disabled={page.offset === 0} onClick={() => onPage(Math.max(0, page.offset - page.limit))}>
          Previous
        </Button>
        <Button variant="secondary" disabled={end >= page.total} onClick={() => onPage(page.offset + page.limit)}>
          Next
        </Button>
      </div>
    </div>
  );
}

export function IssueList({ issues }: { issues: RowIssue[] }) {
  if (!issues.length) return <span className="text-slate-400">—</span>;
  return (
    <ul className="space-y-0.5 whitespace-normal">
      {issues.map((i, k) => (
        <li key={k} className={i.severity === "error" ? "text-red-700" : "text-amber-800"}>
          <span className="font-mono text-xs">{i.code}</span>
          {i.field && <span className="text-slate-500"> ({i.field})</span>}: {i.message}
        </li>
      ))}
    </ul>
  );
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: "red" | "amber" | "green" }) {
  const c = tone === "red" ? "text-red-600" : tone === "amber" ? "text-amber-700" : tone === "green" ? "text-brand-700" : "text-ink";
  return (
    <div className="rounded-xl border border-line bg-white px-3.5 py-2.5">
      <p className="text-xs text-slate-500">{label}</p>
      <p className={`mt-0.5 text-lg font-semibold tracking-tight tnum ${c}`}>{value}</p>
    </div>
  );
}
