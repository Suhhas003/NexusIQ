"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowRight, Lock, Mail, User } from "lucide-react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button, Field } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { validatePassword } from "@/lib/validation";

export default function RegisterPage() {
  const { api, login } = useAuth();
  const router = useRouter();
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pwError = form.password ? validatePassword(form.password) : null;

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (pwError) return;
    setBusy(true);
    setError(null);
    try {
      await api.register(form.email, form.full_name, form.password);
      await login(form.email, form.password);
      router.replace("/onboarding");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Create your account" subtitle="You can create or be added to an organization next.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        {error && <Alert>{error}</Alert>}
        <Field id="full_name" label="Full name" autoComplete="name" required dark icon={User} value={form.full_name}
               onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
        <Field id="email" label="Email" type="email" autoComplete="email" required dark icon={Mail} value={form.email}
               onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <Field id="password" label="Password" type="password" autoComplete="new-password" required dark icon={Lock} value={form.password}
               error={pwError ?? undefined} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <Button type="submit" className="w-full py-3 text-[15px]"
                disabled={busy || !form.full_name || !form.email || !form.password || !!pwError}>
          {busy ? "Creating account…" : <>Create account <ArrowRight className="h-4 w-4" /></>}
        </Button>
        <p className="pt-1 text-center text-sm text-slate-400">
          Already registered? <Link href="/login" className="font-medium text-brand-300 hover:underline">Sign in</Link>
        </p>
      </form>
    </AuthShell>
  );
}
