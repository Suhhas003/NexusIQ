"use client";

import { setDisplayCurrency } from "@/components/chart";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Bell, BookOpenCheck, Bot, ChevronDown, CircleHelp, ClipboardCheck, Database, FileBarChart, FlaskConical,
  Gauge, LayoutDashboard, Library, LogOut, Menu, Network, Route, Scale, Search, Settings, ShieldCheck, Stamp, X,
  type LucideIcon,
} from "lucide-react";
import { GlowCurves, Loader, Logo } from "@/components/brand";
import type { GraphNode } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { NAV } from "@/lib/nav";

const GROUPS = ["Decision pipeline", "Business state", "Support"] as const;

const ICONS: Record<string, LucideIcon> = {
  "": LayoutDashboard, evidence: ShieldCheck, interventions: FlaskConical, planner: Route,
  decisions: BookOpenCheck, approvals: Stamp, outcomes: Gauge, "data-hub": Database, datasets: Library,
  explorer: Scale, graph: Network, reports: FileBarChart, copilot: Bot, settings: Settings,
};

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("");

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { me, loading, currentOrg, selectOrg, logout, api, can } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);
  const [errors, setErrors] = useState<number | null>(null);

  useEffect(() => {
    if (loading) return;
    if (!me) router.replace("/login");
    else if (me.memberships.length === 0) router.replace("/onboarding");
  }, [loading, me, router]);

  useEffect(() => setMenuOpen(false), [pathname]);

  const canFinance = can("finance:read");
  useEffect(() => {
    if (!currentOrg || !canFinance) return;
    api.overviewKpis().then((k) => setErrors(k.available ? k.exceptions?.error ?? 0 : null)).catch(() => setErrors(null));
  }, [api, currentOrg, canFinance, pathname]);

  if (loading || !me || !currentOrg) return <Loader />;
  // Money is shown in the selected organization's currency (set before the pages render).
  setDisplayCurrency(currentOrg.base_currency);

  const active = (slug: string) => (slug === "" ? pathname === "/app" : pathname.startsWith(`/app/${slug}`));

  const sidebar = (
    <nav aria-label="Main" className="relative flex h-full flex-col gap-6 overflow-y-auto px-4 pb-4 pt-6">
      <Link href="/app" className="px-2"><Logo dark /></Link>
      {GROUPS.map((g) => (
        <div key={g}>
          <p className="mb-1.5 px-3 text-[11px] font-medium uppercase tracking-[0.14em] text-slate-500">{g}</p>
          <ul className="space-y-0.5">
            {NAV.filter((n) => n.group === g).map((n) => {
              const Icon = ICONS[n.slug] ?? ClipboardCheck;
              const on = active(n.slug);
              return (
                <li key={n.slug}>
                  <Link
                    href={n.slug ? `/app/${n.slug}` : "/app"}
                    aria-current={on ? "page" : undefined}
                    className={`group flex items-center gap-3 rounded-xl px-3 py-2 text-[14px] transition-all ${
                      on
                        ? "bg-gradient-to-r from-brand-500/30 to-brand-500/10 font-medium text-white shadow-[inset_0_0_0_1px_rgb(126_226_184/0.25)]"
                        : "text-slate-300 hover:bg-white/5 hover:text-white"
                    }`}
                  >
                    <Icon aria-hidden className={`h-[18px] w-[18px] shrink-0 ${on ? "text-brand-300" : "text-slate-400 group-hover:text-slate-200"}`} />
                    <span className="flex-1 truncate" title={n.label}>{n.short ?? n.label}</span>
                    {n.slug === "explorer" && errors ? (
                      <span className="rounded-full bg-brand-400/90 px-1.5 text-[11px] font-semibold text-brand-950 tnum" title="Open reconciliation errors">{errors}</span>
                    ) : n.contribution ? (
                      <span className="text-[10px] font-medium text-slate-500">{n.contribution}</span>
                    ) : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      <div className="relative mt-auto">
        <label htmlFor="org-switch" className="sr-only">Organization</label>
        <div className="glass flex items-center gap-3 rounded-2xl px-3 py-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/10 text-brand-300">
            <Database aria-hidden className="h-4 w-4" />
          </span>
          <div className="min-w-0 flex-1">
            <select id="org-switch" value={currentOrg.organization_id}
                    onChange={(e) => { selectOrg(e.target.value); router.push("/app"); }}
                    className="w-full cursor-pointer appearance-none truncate bg-transparent text-sm font-medium text-white focus:outline-none">
              {me.memberships.map((m) => <option key={m.organization_id} value={m.organization_id} className="text-ink">{m.organization_name}</option>)}
            </select>
            <p className="truncate text-xs capitalize text-slate-400">{currentOrg.role.replace("_", " ")}</p>
          </div>
          <ChevronDown aria-hidden className="h-4 w-4 text-slate-400" />
        </div>
      </div>
    </nav>
  );

  return (
    <div className="min-h-screen md:flex">
      <aside className="relative hidden w-[264px] shrink-0 overflow-hidden bg-night-900 md:sticky md:top-0 md:block md:h-screen">
        <GlowCurves className="opacity-70" />
        {sidebar}
      </aside>
      {menuOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setMenuOpen(false)} />
          <aside id="mobile-nav" className="relative h-full w-[264px] overflow-hidden bg-night-900">
            <GlowCurves className="opacity-70" />
            {sidebar}
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          name={me.user.full_name} email={me.user.email} role={currentOrg.role} errors={errors}
          onMenu={() => setMenuOpen((o) => !o)} menuOpen={menuOpen}
          onSignOut={() => { logout(); router.replace("/login"); }}
        />
        {/* keyed by organization: switching remounts the page, so it loads that organization's data */}
        <main key={currentOrg.organization_id} className="min-w-0 flex-1 px-4 pb-10 pt-6 md:px-8">{children}</main>
      </div>
    </div>
  );
}

function TopBar({ name, email, role, errors, onMenu, menuOpen, onSignOut }: {
  name: string; email: string; role: string; errors: number | null; onMenu: () => void; menuOpen: boolean;
  onSignOut: () => void;
}) {
  const [open, setOpen] = useState<"user" | "help" | null>(null);
  return (
    <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-background/80 px-4 py-3 backdrop-blur md:px-8">
      <button aria-label={menuOpen ? "Close menu" : "Open menu"} aria-expanded={menuOpen} aria-controls="mobile-nav"
              onClick={onMenu} className="rounded-lg border border-line bg-white p-2 md:hidden">
        {menuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
      </button>
      <GlobalSearch />
      <div className="ml-auto flex items-center gap-1">
        <Link href="/app/explorer" className="relative rounded-xl p-2 text-slate-600 hover:bg-white" aria-label={errors ? `${errors} open reconciliation errors` : "Reconciliation exceptions"}>
          <Bell className="h-5 w-5" />
          {errors ? <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-brand-500 ring-2 ring-background" /> : null}
        </Link>
        <div className="relative">
          <button aria-label="Help" aria-expanded={open === "help"} onClick={() => setOpen(open === "help" ? null : "help")}
                  className="rounded-xl p-2 text-slate-600 hover:bg-white">
            <CircleHelp className="h-5 w-5" />
          </button>
          {open === "help" && (
            <div className="card absolute right-0 top-11 w-72 p-4 text-sm animate-rise">
              <p className="font-medium text-ink">Tips</p>
              <ul className="mt-2 space-y-1.5 text-slate-600">
                <li>Press <kbd className="rounded border border-line bg-slate-50 px-1.5 text-xs">/</kbd> to search suppliers, products, orders and invoices.</li>
                <li>Every figure comes from the backend; synthetic data is always labelled.</li>
                <li>Decisions start in <Link className="text-brand-700 underline" href="/app/evidence">Decision Evidence Readiness</Link>.</li>
              </ul>
            </div>
          )}
        </div>
        <div className="relative ml-1">
          <button onClick={() => setOpen(open === "user" ? null : "user")} aria-expanded={open === "user"}
                  className="flex items-center gap-2.5 rounded-xl py-1 pl-1 pr-2 hover:bg-white">
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-brand-100 text-sm font-semibold text-brand-800">{initials(name)}</span>
            <span className="hidden text-sm font-medium text-ink sm:block">{name}</span>
            <ChevronDown aria-hidden className="h-4 w-4 text-slate-500" />
          </button>
          {open === "user" && (
            <div className="card absolute right-0 top-12 w-64 p-2 text-sm animate-rise">
              <div className="px-3 py-2">
                <p className="truncate font-medium text-ink">{name}</p>
                <p className="truncate text-xs text-slate-500">{email}</p>
                <p className="mt-1 text-xs capitalize text-slate-500">{role.replace("_", " ")}</p>
              </div>
              <Link href="/app/settings" className="flex items-center gap-2 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50">
                <Settings className="h-4 w-4" /> Settings
              </Link>
              <button onClick={onSignOut} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-50">
                <LogOut className="h-4 w-4" /> Sign out
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

function GlobalSearch() {
  const { api, can } = useAuth();
  const router = useRouter();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<GraphNode[]>([]);
  const [focus, setFocus] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  const canSearch = can("data:read");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!canSearch || q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => api.graphSearch(q.trim()).then((h) => setHits(h.slice(0, 8))).catch(() => setHits([])), 250);
    return () => clearTimeout(t);
  }, [api, q, canSearch]);

  if (!canSearch) return <div className="flex-1" />;
  return (
    <div className="relative w-full max-w-xl">
      <Search aria-hidden className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
      <input ref={ref} value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => setFocus(true)}
             onBlur={() => setTimeout(() => setFocus(false), 150)} aria-label="Search business objects"
             placeholder="Search suppliers, products, orders, invoices…"
             className="w-full rounded-xl border border-line bg-white py-2.5 pl-10 pr-10 text-sm shadow-sm placeholder:text-slate-400 focus:border-brand-400 focus:outline-none" />
      <kbd className="absolute right-3 top-1/2 -translate-y-1/2 rounded-md border border-line bg-slate-50 px-1.5 text-xs text-slate-500">/</kbd>
      {focus && hits.length > 0 && (
        <ul className="card absolute left-0 right-0 top-12 z-40 max-h-80 overflow-auto p-1.5 animate-rise" role="listbox">
          {hits.map((h) => (
            <li key={h.id}>
              <button onMouseDown={() => { router.push(`/app/graph?node=${encodeURIComponent(h.id)}`); setQ(""); }}
                      className="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-brand-50">
                <span className="truncate"><span className="font-medium text-ink">{h.key}</span>
                  {h.label && h.label !== h.key && <span className="text-slate-500"> · {h.label}</span>}</span>
                <span className="shrink-0 text-xs capitalize text-slate-400">{h.type.replace("_", " ")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
