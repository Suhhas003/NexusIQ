"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Select, Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { NAV } from "@/lib/nav";

const GROUPS = ["Decision pipeline", "Business state", "Support"] as const;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { me, loading, currentOrg, selectOrg, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (loading) return;
    if (!me) router.replace("/login");
    else if (me.memberships.length === 0) router.replace("/onboarding");
  }, [loading, me, router]);

  useEffect(() => setMenuOpen(false), [pathname]);

  if (loading || !me || !currentOrg) {
    return <main className="flex min-h-screen items-center justify-center"><Spinner /></main>;
  }

  const active = (slug: string) => (slug === "" ? pathname === "/app" : pathname.startsWith(`/app/${slug}`));

  const sidebar = (
    <nav aria-label="Main" className="flex h-full flex-col gap-5 overflow-y-auto p-4">
      <Link href="/app" className="text-xl font-bold tracking-tight text-ink">
        NEXUS<span className="text-brand-600">IQ</span>
      </Link>
      <Select id="org-switch" aria-label="Organization" value={currentOrg.organization_id}
              onChange={(e) => { selectOrg(e.target.value); router.push("/app"); }}>
        {me.memberships.map((m) => <option key={m.organization_id} value={m.organization_id}>{m.organization_name}</option>)}
      </Select>
      {GROUPS.map((g) => (
        <div key={g}>
          <p className="mb-1 px-2 text-xs font-semibold uppercase tracking-wide text-slate-400">{g}</p>
          <ul className="space-y-0.5">
            {NAV.filter((n) => n.group === g).map((n) => (
              <li key={n.slug}>
                <Link
                  href={n.slug ? `/app/${n.slug}` : "/app"}
                  aria-current={active(n.slug) ? "page" : undefined}
                  className={`flex items-center justify-between rounded-md px-2 py-1.5 text-sm ${
                    active(n.slug) ? "bg-brand-50 font-medium text-brand-700" : "text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  <span>{n.label}</span>
                  {n.contribution && <span className="text-[10px] font-semibold text-slate-400">{n.contribution}</span>}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <div className="mt-auto border-t border-slate-200 pt-3 text-xs text-slate-500">
        <p className="truncate font-medium text-slate-700">{me.user.full_name}</p>
        <p className="truncate">{currentOrg.role.replace("_", " ")} · {me.user.email}</p>
        <button className="mt-2 text-brand-700 hover:underline" onClick={() => { logout(); router.replace("/login"); }}>
          Sign out
        </button>
      </div>
    </nav>
  );

  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-64 shrink-0 border-r border-slate-200 bg-white md:block md:h-screen md:sticky md:top-0">
        {sidebar}
      </aside>
      <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 md:hidden">
        <span className="font-bold">NEXUS<span className="text-brand-600">IQ</span></span>
        <button aria-expanded={menuOpen} aria-controls="mobile-nav" onClick={() => setMenuOpen((o) => !o)}
                className="rounded border border-slate-300 px-2 py-1 text-sm">Menu</button>
      </div>
      {menuOpen && <div id="mobile-nav" className="border-b border-slate-200 bg-white md:hidden">{sidebar}</div>}
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8">{children}</main>
    </div>
  );
}
