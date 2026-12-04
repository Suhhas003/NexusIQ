"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthShell } from "@/components/AuthShell";
import { Loader } from "@/components/brand";
import { Alert, Button, Field } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD"];

export default function OnboardingPage() {
  const { me, loading, api, refresh, selectOrg, logout } = useAuth();
  const router = useRouter();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState("INR");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!loading && !me) router.replace("/login");
  }, [loading, me, router]);

  if (loading || !me) {
    return <Loader />;
  }

  async function onCreate(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const org = await api.createOrganization({ name, base_currency: currency });
      selectOrg(org.id);
      await refresh();
      router.replace("/app");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Organization workspace" subtitle={`Signed in as ${me.user.email}`}>
      {me.memberships.length > 0 && (
        <div className="mb-6 space-y-2">
          <p className="text-sm font-medium text-slate-200">Your organizations</p>
          <ul className="divide-y divide-white/10 rounded-2xl border border-white/10">
            {me.memberships.map((m) => (
              <li key={m.organization_id} className="flex items-center justify-between px-3.5 py-2.5 text-sm text-white">
                <span>{m.organization_name} <span className="text-slate-400">· {m.role.replace("_", " ")}</span></span>
                <Button variant="secondary" onClick={() => { selectOrg(m.organization_id); router.push("/app"); }}>
                  Open
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <form onSubmit={onCreate} className="space-y-4">
        <p className="text-sm font-medium text-slate-200">Create a new organization</p>
        {error && <Alert>{error}</Alert>}
        <Field id="org_name" label="Organization name" required minLength={2} value={name} dark
               onChange={(e) => setName(e.target.value)} placeholder="e.g. ABC Retail" />
        <div className="space-y-1.5">
          <label htmlFor="currency" className="block text-sm font-medium text-slate-200">Base currency</label>
          <select id="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}
                  className="block w-full rounded-xl border border-white/15 bg-white/[0.04] px-3 py-2.5 text-sm text-white focus:border-brand-300/70 focus:outline-none">
            {CURRENCIES.map((c) => <option key={c} className="text-ink">{c}</option>)}
          </select>
        </div>
        <p className="text-xs text-slate-400">
          You become the Owner. To join an existing organization, ask its Owner or Admin to add your email.
        </p>
        <Button type="submit" className="w-full" disabled={busy || name.trim().length < 2}>
          {busy ? "Creating…" : "Create organization"}
        </Button>
        <button type="button" onClick={() => { logout(); router.replace("/login"); }}
                className="w-full text-center text-sm text-slate-400 hover:text-white">
          Sign out
        </button>
      </form>
    </AuthShell>
  );
}
