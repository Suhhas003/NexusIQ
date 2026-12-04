"use client";

import { useEffect, useMemo, useRef, useState } from "react";

export interface G3Node { id: string; type: string; depth?: number; missing?: boolean; label?: string }
export interface G3Edge { source: string; target: string }
type Vec = [number, number, number];

/** Small deterministic hash so the same graph always gets the same starting layout. */
function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return (h >>> 0) / 4294967296;
}

/** 3D force layout: pairwise repulsion, edge springs, pull to the centre. Runs once per graph. */
export function layout3d(nodes: G3Node[], edges: G3Edge[], centre: string | null, iterations = 220): Map<string, Vec> {
  const pos = new Map<string, Vec>();
  nodes.forEach((n) => {
    const u = hash(n.id), v = hash(n.id + "#");
    const r = n.id === centre ? 0 : 60 + 50 * (n.depth ?? 1);
    const th = 2 * Math.PI * u, ph = Math.acos(2 * v - 1);
    pos.set(n.id, [r * Math.sin(ph) * Math.cos(th), r * Math.sin(ph) * Math.sin(th), r * Math.cos(ph)]);
  });
  const ids = nodes.map((n) => n.id);
  const links = edges.filter((e) => pos.has(e.source) && pos.has(e.target));
  for (let it = 0; it < iterations; it++) {
    const cool = 1 - it / iterations;
    const f = new Map<string, Vec>(ids.map((id) => [id, [0, 0, 0]]));
    for (let i = 0; i < ids.length; i++) {
      const a = pos.get(ids[i])!;
      for (let j = i + 1; j < ids.length; j++) {
        const b = pos.get(ids[j])!;
        const d: Vec = [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
        const dist2 = Math.max(25, d[0] ** 2 + d[1] ** 2 + d[2] ** 2);
        const k = 2400 / dist2;
        const fa = f.get(ids[i])!, fb = f.get(ids[j])!;
        for (let c = 0; c < 3; c++) { fa[c] += d[c] * k / Math.sqrt(dist2); fb[c] -= d[c] * k / Math.sqrt(dist2); }
      }
    }
    for (const e of links) {
      const a = pos.get(e.source)!, b = pos.get(e.target)!;
      const d: Vec = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      const dist = Math.max(1, Math.hypot(...d));
      const k = (dist - 55) * 0.04;
      const fa = f.get(e.source)!, fb = f.get(e.target)!;
      for (let c = 0; c < 3; c++) { fa[c] += (d[c] / dist) * k; fb[c] -= (d[c] / dist) * k; }
    }
    for (const id of ids) {
      const p = pos.get(id)!, fv = f.get(id)!;
      if (id === centre) { p[0] = p[1] = p[2] = 0; continue; }
      for (let c = 0; c < 3; c++) p[c] += Math.max(-8, Math.min(8, (fv[c] - p[c] * 0.004) * 4 * cool));
    }
  }
  return pos;
}

/**
 * Rotating 3D view of a graph neighbourhood, drawn as SVG with a perspective projection.
 * Drag to rotate; click a node to re-centre. Auto-rotation stops when the user prefers reduced motion.
 */
export function Graph3D({ nodes, edges, centre, colors, height = 460, onNodeClick, ariaLabel }: {
  nodes: G3Node[]; edges: G3Edge[]; centre: string | null; colors: Record<string, string>; height?: number;
  onNodeClick?: (id: string) => void; ariaLabel?: string;
}) {
  const pos = useMemo(() => layout3d(nodes, edges, centre), [nodes, edges, centre]);
  const [rot, setRot] = useState({ yaw: 0.4, pitch: -0.25 });
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [width, setWidth] = useState(800);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let raf = 0;
    const tick = () => {
      if (!drag.current && !hover) setRot((r) => ({ ...r, yaw: r.yaw + 0.0035 }));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [hover]);

  const scale = Math.min(width, height) / 320;
  const proj = useMemo(() => {
    const cy = Math.cos(rot.yaw), sy = Math.sin(rot.yaw), cp = Math.cos(rot.pitch), sp = Math.sin(rot.pitch);
    const out = new Map<string, { x: number; y: number; z: number; s: number }>();
    pos.forEach(([x, y, z], id) => {
      const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
      const y1 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      const s = 420 / (420 + z2);
      out.set(id, { x: width / 2 + x1 * s * scale, y: height / 2 + y1 * s * scale, z: z2, s });
    });
    return out;
  }, [pos, rot, width, height, scale]);

  const order = [...nodes].sort((a, b) => (proj.get(b.id)?.z ?? 0) - (proj.get(a.id)?.z ?? 0));
  const hovered = hover ? nodes.find((n) => n.id === hover) : null;

  return (
    <div ref={box} className="relative w-full select-none overflow-hidden rounded-2xl bg-gradient-to-b from-night-900 to-night-800"
      style={{ height }} role="img" aria-label={ariaLabel}
      onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, moved: false }; (e.target as Element).setPointerCapture?.(e.pointerId); }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        const dx = e.clientX - d.x, dy = e.clientY - d.y;
        if (Math.abs(dx) + Math.abs(dy) > 2) d.moved = true;
        d.x = e.clientX; d.y = e.clientY;
        setRot((r) => ({ yaw: r.yaw + dx * 0.008, pitch: Math.max(-1.3, Math.min(1.3, r.pitch + dy * 0.008)) }));
      }}
      onPointerUp={() => { setTimeout(() => { drag.current = null; }, 0); }}>
      <svg width={width} height={height} className="absolute inset-0">
        {edges.map((e, i) => {
          const a = proj.get(e.source), b = proj.get(e.target);
          if (!a || !b) return null;
          const lit = hover && (e.source === hover || e.target === hover);
          return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
            stroke={lit ? "#7ee2b8" : "rgb(148 163 184)"} strokeOpacity={lit ? 0.9 : 0.12 + 0.25 * Math.min(a.s, b.s)}
            strokeWidth={lit ? 1.6 : 1} />;
        })}
        {order.map((n) => {
          const p = proj.get(n.id);
          if (!p) return null;
          const r = (n.id === centre ? 11 : n.depth === 1 ? 7 : 5) * p.s * Math.max(0.8, scale * 0.8);
          return (
            <g key={n.id} className="cursor-pointer" opacity={0.45 + 0.55 * Math.min(1, p.s)}
              onPointerEnter={() => setHover(n.id)} onPointerLeave={() => setHover(null)}
              onClick={() => { if (!drag.current?.moved) onNodeClick?.(n.id); }}>
              {n.id === centre && <circle cx={p.x} cy={p.y} r={r * 2.2} fill="#7ee2b8" opacity={0.18} />}
              <circle cx={p.x} cy={p.y} r={r} fill={colors[n.type] ?? "#94a3b8"}
                stroke={n.missing ? "#ef4444" : "rgb(255 255 255 / 0.6)"} strokeWidth={n.missing ? 2.5 : 0.8} />
              {(n.id === centre || nodes.length <= 30) && (
                <text x={p.x + r + 4} y={p.y + 3} fontSize={10} fill="rgb(226 232 240)">{n.id.split(":")[1] ?? n.id}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hovered && (
        <div className="pointer-events-none absolute left-3 top-3 rounded-xl bg-white/10 px-3 py-2 text-xs text-white backdrop-blur">
          <p className="font-medium">{hovered.id}</p>
          {hovered.label && <p className="text-slate-300">{hovered.label}</p>}
          {hovered.missing && <p className="text-red-300">not in master data</p>}
        </div>
      )}
      <p className="pointer-events-none absolute bottom-2 right-3 text-[11px] text-slate-400">Drag to rotate · click a node to re-centre</p>
    </div>
  );
}
