import type { ReactNode } from "react";
import { Badge, Button, type Tone } from "@/components/ui";
import type { Page, RowIssue } from "@/lib/api";

const STATUS_TONE: Record<string, Tone> = {
  uploaded: "amber", validated: "brand", committing: "amber", committed: "green", failed: "red",
  accepted: "green", rejected: "red", pending: "slate",
  queued: "slate", running: "amber", succeeded: "green",
  error: "red", warning: "amber",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "slate"}>{status}</Badge>;
}

export function SyntheticBadge({ synthetic }: { synthetic: boolean }) {
  return synthetic ? <Badge tone="amber">Synthetic</Badge> : null;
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
    <div className="overflow-x-auto rounded-md border border-slate-200">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-50">
          <tr>
            {head.map((h, i) => (
              <th key={i} scope="col" className="whitespace-nowrap px-3 py-2 text-left font-medium text-slate-600">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 bg-white">
          {empty ? (
            <tr><td colSpan={head.length} className="px-3 py-4 text-center text-slate-500">No rows.</td></tr>
          ) : children}
        </tbody>
      </table>
    </div>
  );
}

export const Td = ({ children, className = "" }: { children: ReactNode; className?: string }) => (
  <td className={`whitespace-nowrap px-3 py-1.5 align-top ${className}`}>{children}</td>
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
  const c = tone === "red" ? "text-red-700" : tone === "amber" ? "text-amber-700" : tone === "green" ? "text-emerald-700" : "text-ink";
  return (
    <div className="rounded-md border border-slate-200 px-3 py-2">
      <p className="text-xs text-slate-500">{label}</p>
      <p className={`text-lg font-semibold ${c}`}>{value}</p>
    </div>
  );
}
