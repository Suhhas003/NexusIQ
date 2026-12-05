import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import type { LucideIcon } from "lucide-react";

export function Button({ className = "", variant = "primary", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
}) {
  const v = {
    primary: "bg-gradient-to-b from-brand-300 to-brand-400 text-brand-950 shadow-[0_1px_0_rgb(255_255_255/0.4)_inset,0_6px_16px_-8px_rgb(31_146_104/0.6)] hover:from-brand-200 hover:to-brand-300 disabled:from-slate-200 disabled:to-slate-200 disabled:text-slate-500 disabled:shadow-none",
    secondary: "bg-white text-ink border border-line hover:border-slate-300 hover:bg-slate-50 disabled:text-slate-400",
    danger: "bg-white text-red-700 border border-red-200 hover:bg-red-50 disabled:text-slate-400",
    ghost: "text-brand-700 hover:bg-brand-50 disabled:text-slate-400",
  }[variant];
  return (
    <button
      className={`inline-flex items-center justify-center gap-1.5 rounded-xl px-3.5 py-2 text-sm font-medium transition-all active:scale-[0.98] disabled:cursor-not-allowed ${v} ${className}`}
      {...p}
    />
  );
}

export function Field({ label, id, error, icon: Icon, trailing, dark = false, ...p }: InputHTMLAttributes<HTMLInputElement> & {
  label: string; id: string; error?: string; icon?: LucideIcon; trailing?: ReactNode; dark?: boolean;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={`block text-sm font-medium ${dark ? "text-slate-200" : "text-slate-700"}`}>{label}</label>
      <div className="relative">
        {Icon && <Icon aria-hidden className={`pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 ${dark ? "text-slate-400" : "text-slate-400"}`} />}
        <input
          id={id}
          aria-invalid={!!error}
          className={`block w-full rounded-xl px-3 py-2.5 text-sm transition-colors focus:outline-none ${Icon ? "pl-10" : ""} ${trailing ? "pr-10" : ""} ${
            dark
              ? "border border-white/15 bg-white/[0.04] text-white placeholder:text-slate-500 focus:border-brand-300/70 focus:bg-white/[0.06]"
              : "border border-line bg-white text-ink shadow-sm placeholder:text-slate-400 focus:border-brand-400"
          }`}
          {...p}
        />
        {trailing && <div className="absolute right-2 top-1/2 -translate-y-1/2">{trailing}</div>}
      </div>
      {error && <p className="text-xs text-red-500">{error}</p>}
    </div>
  );
}

export function Select({ label, id, children, className = "", ...p }: SelectHTMLAttributes<HTMLSelectElement> & { label?: string; id: string }) {
  return (
    <div className="space-y-1.5">
      {label && <label htmlFor={id} className="block text-sm font-medium text-slate-700">{label}</label>}
      <select id={id} className={`block w-full rounded-xl border border-line bg-white px-3 py-2 text-sm shadow-sm focus:border-brand-400 focus:outline-none ${className}`} {...p}>
        {children}
      </select>
    </div>
  );
}

export function Card({ title, children, actions, icon: Icon, className = "" }: {
  title?: string; children: ReactNode; actions?: ReactNode; icon?: LucideIcon; className?: string;
}) {
  return (
    <section className={`card p-5 animate-rise ${className}`}>
      {(title || actions) && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          {title && (
            <h2 className="flex items-center gap-2 text-[15px] font-semibold tracking-tight text-ink">
              {Icon && <Icon aria-hidden className="h-[18px] w-[18px] text-brand-600" />}
              {title}
            </h2>
          )}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function Alert({ kind = "error", children }: { kind?: "error" | "info" | "success" | "warning"; children: ReactNode }) {
  const c = {
    error: "border-red-200 bg-red-50 text-red-800",
    info: "border-sky-200 bg-sky-50 text-sky-900",
    success: "border-brand-200 bg-brand-50 text-brand-900",
    warning: "border-amber-200 bg-amber-50 text-amber-900",
  }[kind];
  return (
    <div role={kind === "error" ? "alert" : "status"} className={`rounded-xl border px-3.5 py-2.5 text-sm ${c}`}>
      {children}
    </div>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-brand-100 border-t-brand-500" />
      {label}
    </div>
  );
}

/** Placeholder block shown while data loads. */
export const Skeleton = ({ className = "h-24" }: { className?: string }) => (
  <div className={`animate-pulse rounded-2xl bg-slate-200/60 ${className}`} aria-hidden />
);

export type Tone = "slate" | "brand" | "amber" | "red" | "green" | "violet";

export function Badge({ children, tone = "slate", title }: { children: ReactNode; tone?: Tone; title?: string }) {
  const c = {
    slate: "bg-slate-100 text-slate-700",
    brand: "bg-brand-50 text-brand-800 ring-1 ring-brand-100",
    amber: "bg-amber-50 text-amber-800 ring-1 ring-amber-100",
    red: "bg-red-50 text-red-700 ring-1 ring-red-100",
    green: "bg-brand-50 text-brand-800 ring-1 ring-brand-100",
    violet: "bg-violet-50 text-violet-800 ring-1 ring-violet-100",
  }[tone];
  return <span title={title} className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${c}`}>{children}</span>;
}

/** Page title block: title, subtitle and right-aligned actions. */
export function PageHeader({ title, subtitle, actions, eyebrow }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3 animate-fade">
      <div>
        {eyebrow && <div className="mb-2 flex flex-wrap gap-2">{eyebrow}</div>}
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 text-[15px] text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** Change chip: green up, red down (or reversed when lower is better). */
export function Delta({ pct, goodWhenDown = false, label }: { pct: number | null | undefined; goodWhenDown?: boolean; label?: string }) {
  if (pct === null || pct === undefined) return null;
  const up = pct >= 0;
  const good = goodWhenDown ? !up : up;
  return (
    <span title={label} className={`inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-xs font-medium tnum ${good ? "bg-brand-50 text-brand-700" : "bg-red-50 text-red-600"}`}>
      {up ? "↑" : "↓"} {Math.abs(pct).toFixed(1)}%
    </span>
  );
}
