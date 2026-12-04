import type { ReactNode } from "react";

/** The NexusIQ "N" mark: two slanted strokes joined by a diagonal (original artwork for this project). */
export function NMark({ className = "h-5 w-6", gradient = true }: { className?: string; gradient?: boolean }) {
  return (
    <svg viewBox="0 0 26 20" className={className} aria-hidden="true">
      {gradient && (
        <defs>
          <linearGradient id="nmark" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#a8f0cf" />
            <stop offset="1" stopColor="#3fb383" />
          </linearGradient>
        </defs>
      )}
      <path d="M1 19 L7 1 L14 13 L18 1 L25 1 L19 19 L12 7 L8 19 Z" fill={gradient ? "url(#nmark)" : "currentColor"} />
    </svg>
  );
}

export function Logo({ dark = false, size = "md" }: { dark?: boolean; size?: "md" | "lg" }) {
  const text = size === "lg" ? "text-3xl" : "text-[17px]";
  const mark = size === "lg" ? "h-8 w-10" : "h-[18px] w-[22px]";
  return (
    <span className={`inline-flex items-center gap-2 font-semibold tracking-tight ${text} ${dark ? "text-white" : "text-ink"}`}>
      <NMark className={mark} />
      NexusIQ
    </span>
  );
}

/** Glass tile with the N mark, stacked on two translucent plates (sign-in and loader). */
export function GlassN({ size = 220, animate = true }: { size?: number; animate?: boolean }) {
  return (
    <div className={animate ? "animate-float" : ""} style={{ width: size, height: size }} aria-hidden="true">
      <svg viewBox="0 0 220 220" width={size} height={size}>
        <defs>
          <linearGradient id="gl-face" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#ffffff" stopOpacity="0.26" />
            <stop offset="0.55" stopColor="#7ee2b8" stopOpacity="0.08" />
            <stop offset="1" stopColor="#7ee2b8" stopOpacity="0.18" />
          </linearGradient>
          <linearGradient id="gl-edge" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#d6fff0" stopOpacity="0.9" />
            <stop offset="1" stopColor="#7ee2b8" stopOpacity="0.35" />
          </linearGradient>
          <linearGradient id="gl-n" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#c4f7e0" />
            <stop offset="1" stopColor="#3fb383" />
          </linearGradient>
          <filter id="gl-glow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="10" />
          </filter>
        </defs>
        <rect x="58" y="28" width="134" height="134" rx="30" fill="none" stroke="rgb(255 255 255 / 0.16)" />
        <rect x="24" y="62" width="134" height="134" rx="30" fill="rgb(126 226 184 / 0.04)" stroke="rgb(126 226 184 / 0.22)" />
        <rect x="52" y="64" width="116" height="100" rx="26" fill="#7ee2b8" opacity="0.22" filter="url(#gl-glow)" />
        <rect x="40" y="44" width="140" height="140" rx="32" fill="url(#gl-face)" stroke="url(#gl-edge)" strokeWidth="1.5" />
        <path d="M72 150 L94 78 L120 128 L134 78 L158 78 L136 150 L110 100 L96 150 Z" fill="url(#gl-n)" />
      </svg>
    </div>
  );
}

/** Thin glowing mint curves for night backgrounds. */
export function GlowCurves({ className = "" }: { className?: string }) {
  return (
    <svg className={`pointer-events-none absolute inset-0 h-full w-full ${className}`} viewBox="0 0 1000 700"
         preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="gc" x1="0" x2="1">
          <stop offset="0" stopColor="#7ee2b8" stopOpacity="0" />
          <stop offset="0.6" stopColor="#7ee2b8" stopOpacity="0.75" />
          <stop offset="1" stopColor="#7ee2b8" stopOpacity="0" />
        </linearGradient>
        <radialGradient id="gr" cx="0.1" cy="1" r="0.6">
          <stop offset="0" stopColor="#2fb07e" stopOpacity="0.28" />
          <stop offset="1" stopColor="#2fb07e" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="1000" height="700" fill="url(#gr)" />
      <path d="M-40 640 C 220 520, 420 560, 700 700" stroke="url(#gc)" strokeWidth="1.6" fill="none" />
      <path d="M640 -20 C 760 120, 880 170, 1040 190" stroke="url(#gc)" strokeWidth="1.4" fill="none" />
      <path d="M0 690 C 260 590, 460 610, 760 720" stroke="url(#gc)" strokeWidth="0.8" fill="none" opacity="0.5" />
    </svg>
  );
}

/** Mint italic serif accent word inside a heading. */
export const Accent = ({ children }: { children: ReactNode }) => (
  <span className="font-serif font-normal italic text-brand-400">{children}</span>
);

/** Full-screen loader: light card with the mark and an indeterminate mint bar. */
export function Loader({ label = "Connecting your business intelligence…" }: { label?: string }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-background px-4" role="status" aria-live="polite">
      <div className="card relative w-full max-w-sm overflow-hidden px-8 pb-10 pt-9 text-center animate-rise">
        <NMark className="mx-auto h-9 w-11" />
        <p className="mt-3 text-2xl font-semibold tracking-tight text-ink">NexusIQ</p>
        <p className="mt-1 text-sm text-slate-500">{label}</p>
        <div className="mx-auto mt-5 h-1.5 w-48 overflow-hidden rounded-full bg-brand-100">
          <div className="h-full w-2/5 rounded-full bg-gradient-to-r from-brand-300 to-brand-500 animate-progress" />
        </div>
        <svg className="absolute inset-x-0 bottom-0 h-10 w-full" viewBox="0 0 400 40" preserveAspectRatio="none" aria-hidden="true">
          <path d="M0 30 C 80 5, 160 40, 240 20 S 360 10, 400 25 L400 40 L0 40 Z" fill="#a8ebcd" opacity="0.35" />
        </svg>
      </div>
    </main>
  );
}
