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

const nf = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 });

/** Display formatting only: values arrive from the backend as exact decimal strings. */
export function fmtNum(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return Number.isFinite(n) ? nf.format(n) : String(v);
}

export function fmtMoney(v: string | number | null | undefined, currency = "INR"): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  const sym = currency === "INR" ? "₹" : `${currency} `;
  return `${n < 0 ? "−" : ""}${sym}${nf2.format(Math.abs(n))}`;
}
