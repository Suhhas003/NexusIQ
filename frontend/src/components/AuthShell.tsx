import type { ReactNode } from "react";
import { GlassN, GlowCurves, Logo } from "@/components/brand";

/** Dark glass layout for sign-in, registration and onboarding. */
export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-night-900 px-4 py-10">
      <GlowCurves />
      <div className="relative grid w-full max-w-5xl items-center gap-10 md:grid-cols-[1fr_1.1fr]">
        <div className="hidden justify-center md:flex">
          <GlassN size={300} />
        </div>
        <div className="mx-auto w-full max-w-md animate-rise">
          <div className="mb-7 text-center">
            <Logo dark size="lg" />
            <p className="mt-2 text-[15px] text-slate-400">Reconcile. Prove. Decide. Record.</p>
          </div>
          <div className="glass rounded-3xl p-7 md:p-8">
            <h1 className="text-2xl font-semibold tracking-tight text-white">{title}</h1>
            {subtitle && <p className="mt-1 text-sm text-slate-400">{subtitle}</p>}
            <div className="mt-6">{children}</div>
          </div>
        </div>
      </div>
    </main>
  );
}
