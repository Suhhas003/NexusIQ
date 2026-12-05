"use client";

import { useEffect, useRef } from "react";
import type { EChartsOption, ECharts } from "echarts";

/** ECharts wrapper: loads echarts on the client only, resizes with its container, disposes on unmount. */
export function EChart({ option, height = 280, onNodeClick, ariaLabel }: {
  option: EChartsOption;
  height?: number;
  onNodeClick?: (name: string, data: unknown) => void;
  ariaLabel: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<ECharts | null>(null);
  const clickRef = useRef(onNodeClick);
  clickRef.current = onNodeClick;

  useEffect(() => {
    let disposed = false;
    let ro: ResizeObserver | null = null;
    import("echarts").then((echarts) => {
      if (disposed || !ref.current) return;
      chart.current = echarts.init(ref.current, undefined, { renderer: "canvas" });
      chart.current.on("click", (p) => clickRef.current?.(String(p.name), p.data));
      ro = new ResizeObserver(() => chart.current?.resize());
      ro.observe(ref.current);
      chart.current.setOption(option);
    });
    return () => {
      disposed = true;
      ro?.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
    // init once; option updates handled below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    chart.current?.setOption(option, { notMerge: true });
  }, [option]);

  return <div ref={ref} role="img" aria-label={ariaLabel} style={{ height, width: "100%" }} />;
}

/* Display currency: set from the selected organization (``setDisplayCurrency``); INR groups digits in lakhs. */
let displayCurrency = "INR";
const SYMBOL: Record<string, string> = { INR: "₹", GBP: "£", USD: "$", EUR: "€", BRL: "R$" };
const locale = () => (displayCurrency === "INR" ? "en-IN" : "en-GB");
const nf = () => new Intl.NumberFormat(locale(), { maximumFractionDigits: 2, minimumFractionDigits: 0 });
const nf2 = () => new Intl.NumberFormat(locale(), { maximumFractionDigits: 2, minimumFractionDigits: 2 });

export function setDisplayCurrency(currency: string | null | undefined): void {
  displayCurrency = (currency || "INR").toUpperCase();
}

export function getDisplayCurrency(): string {
  return displayCurrency;
}

/** Display formatting only: values arrive from the backend as exact decimal strings. */
export function fmtNum(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return Number.isFinite(n) ? nf().format(n) : String(v);
}

export function fmtMoney(v: string | number | null | undefined, currency?: string): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  const c = (currency || displayCurrency).toUpperCase();
  const sym = SYMBOL[c] ?? `${c} `;
  return `${n < 0 ? "−" : ""}${sym}${nf2().format(Math.abs(n))}`;
}

/** Brand palette for charts (mint first; semantic colours for status). */
export const CHART = {
  mint: "#2fb07e", mintSoft: "#7ee2b8", mintDeep: "#187453", ink: "#0e1714", grid: "#eef2f0", axis: "#94a3b8",
  amber: "#f59e0b", red: "#ef4444", slate: "#cbd5e1",
};

/** Vertical mint gradient for area fills (ECharts linear-gradient object). */
export const mintFill = (top = 0.32) => ({
  type: "linear" as const, x: 0, y: 0, x2: 0, y2: 1,
  colorStops: [{ offset: 0, color: `rgba(47,176,126,${top})` }, { offset: 1, color: "rgba(47,176,126,0)" }],
});

/** Tiny inline area sparkline (decorative: the exact numbers are shown next to it). */
export function Sparkline({ values, color = CHART.mint, height = 44 }: { values: number[]; color?: string; height?: number }) {
  if (values.length < 2) return null;
  const w = 160;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * w, height - 4 - ((v - min) / span) * (height - 10)]);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const id = `sp-${color.replace("#", "")}`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className="h-11 w-full" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.28" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${line} L${w},${height} L0,${height} Z`} fill={`url(#${id})`} />
      <path d={line} fill="none" stroke={color} strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
}
