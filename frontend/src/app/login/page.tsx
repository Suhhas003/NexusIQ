"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowRight, Eye, EyeOff, Lock, Mail } from "lucide-react";
import { AuthShell } from "@/components/AuthShell";
import { Alert, Button, Field } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function LoginPage() {
  const { login, api } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      const me = await api.me();
      router.replace(me.memberships.length ? "/app" : "/onboarding");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Sign in" subtitle="Access your organization workspace.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        {error && <Alert>{error}</Alert>}
        <Field id="email" label="Email" type="email" autoComplete="email" required value={email} dark icon={Mail}
               placeholder="name@company.com" onChange={(e) => setEmail(e.target.value)} />
        <Field id="password" label="Password" type={show ? "text" : "password"} autoComplete="current-password" required
               value={password} dark icon={Lock} placeholder="Enter your password"
               onChange={(e) => setPassword(e.target.value)}
               trailing={
                 <button type="button" onClick={() => setShow((v) => !v)} aria-label={show ? "Hide password" : "Show password"}
                         className="rounded-lg p-1.5 text-slate-400 hover:text-white">
                   {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                 </button>
               } />
        <Button type="submit" className="w-full py-3 text-[15px]" disabled={busy || !email || !password}>
          {busy ? "Signing in…" : <>Sign in <ArrowRight className="h-4 w-4" /></>}
        </Button>
        <p className="pt-1 text-center text-sm text-slate-400">
          No account? <Link href="/register" className="font-medium text-brand-300 hover:underline">Register</Link>
        </p>
      </form>
    </AuthShell>
  );
}
