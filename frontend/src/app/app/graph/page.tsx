"use client";

import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Box, Network, Radar, Share2 } from "lucide-react";
import { Accent } from "@/components/brand";
import { EChart, fmtMoney } from "@/components/chart";
import { Graph3D } from "@/components/Graph3D";
import { Table, Td } from "@/components/data";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Skeleton } from "@/components/ui";
import { errorMessage, type GraphNode, type GraphSummary, type Impact, type Neighborhood } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const TYPE_COLORS: Record<string, string> = {
  supplier: "#7c3aed", customer: "#0891b2", product: "#2fb07e", purchase_order: "#9333ea", goods_receipt: "#a855f7",
  sales_order: "#0284c7", fulfilment: "#38bdf8", invoice: "#ea580c", payment: "#ca8a04", account: "#475569",
};
const TYPES = Object.keys(TYPE_COLORS);

export default function GraphPage() {
  const { api } = useAuth();
  const [summary, setSummary] = useState<GraphSummary | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<GraphNode[]>([]);
  const [center, setCenter] = useState<string | null>(null);
  const [depth, setDepth] = useState(1);
  const [nb, setNb] = useState<Neighborhood | null>(null);
  const [impact, setImpact] = useState<Impact | null>(null);
  const [impactDepth, setImpactDepth] = useState(3);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"2d" | "3d">("2d");

  useEffect(() => {
    const node = new URLSearchParams(window.location.search).get("node");
    if (node) setCenter(node);
  }, []);

  useEffect(() => {
    if (center) window.history.replaceState(null, "", `/app/graph?node=${encodeURIComponent(center)}`);
  }, [center]);

  useEffect(() => {
    api.graphSummary().then(setSummary).catch((e) => setError(errorMessage(e)));
  }, [api]);

  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => api.graphSearch(q.trim()).then(setHits).catch(() => setHits([])), 250);
    return () => clearTimeout(t);
  }, [api, q]);

  useEffect(() => {
    if (!center) return;
    setImpact(null);
    api.graphNeighborhood(center, depth, 120).then(setNb).catch((e) => setError(errorMessage(e)));
  }, [api, center, depth]);

  const option = useMemo<EChartsOption | null>(() => {
    if (!nb) return null;
    return {
      tooltip: {
        formatter: (p: unknown) => {
          const d = (p as { dataType: string; data: { id?: string; type?: string; missing?: boolean; label?: string; source?: string; target?: string; edgeType?: string } });
          return d.dataType === "edge" ? `${d.data.source} —${d.data.edgeType}→ ${d.data.target}`
            : `${d.data.id}${d.data.label && d.data.label !== d.data.id?.split(":")[1] ? `<br/>${d.data.label}` : ""}${d.data.missing ? "<br/><b>not in master data</b>" : ""}`;
        },
      },
      legend: [{ data: TYPES, top: 0, type: "scroll" }],
      series: [{
        type: "graph", layout: "force", roam: true, draggable: true,
        force: { repulsion: 140, edgeLength: [40, 90], gravity: 0.08 },
        categories: TYPES.map((t) => ({ name: t, itemStyle: { color: TYPE_COLORS[t] } })),
        edgeSymbol: ["none", "arrow"], edgeSymbolSize: 6,
        label: { show: nb.nodes.length <= 40, position: "right", fontSize: 10 },
        data: nb.nodes.map((n) => ({
          id: n.id, name: n.id, type: n.type, label: n.label, missing: n.missing,
          category: Math.max(0, TYPES.indexOf(n.type)),
          symbolSize: n.id === nb.center ? 26 : n.depth === 1 ? 14 : 9,
          itemStyle: n.missing ? { borderColor: "#dc2626", borderWidth: 3 } : undefined,
        })),
        links: nb.edges.map((e) => ({ source: e.source, target: e.target, edgeType: e.relation ? `${e.type} (${e.relation})` : e.type })),
        lineStyle: { color: "#94a3b8", opacity: 0.7 },
      }],
    } as EChartsOption;
  }, [nb]);

  async function runImpact() {
    if (!center) return;
    try { setImpact(await api.graphImpact(center, impactDepth)); } catch (e) { setError(errorMessage(e)); }
  }

  return (
    <div className="max-w-7xl space-y-5">
      <PageHeader
        eyebrow={<Badge tone="brand">C1</Badge>}
        title={<>Dependency <Accent>graph</Accent></>}
        subtitle="Every committed record as one typed graph. Edges point the way an effect travels, so the impact trace answers “what depends on this?”. Missing references stay as red-ringed nodes."
      />
      {error && <Alert>{error}</Alert>}
      {!summary ? <Skeleton className="h-40" /> : summary.nodes === 0 ? (
        <Alert kind="info">The graph is empty. Commit data in the Business Data Hub first.</Alert>
      ) : (
        <>
          <Card title="Graph summary" icon={Network}>
            <div className="flex flex-wrap gap-2 text-sm">
              <Badge tone="brand">{summary.nodes} nodes</Badge>
              <Badge tone="brand">{summary.edges} edges</Badge>
              {Object.entries(summary.node_types).map(([t, n]) => <Badge key={t}>{t.replaceAll("_", " ")}: {n}</Badge>)}
            </div>
            {summary.missing_nodes.length > 0 && (
              <p className="mt-3 text-sm">
                <span className="font-medium text-red-700">Referenced but missing:</span>{" "}
                {summary.missing_nodes.map((m) => (
                  <button key={m} className="mr-2 text-red-700 underline" onClick={() => setCenter(m)}>{m}</button>
                ))}
              </p>
            )}
          </Card>

          <Card title="Explore" icon={Share2} actions={
            <div className="inline-flex rounded-xl border border-line bg-slate-50 p-0.5 text-sm" role="tablist" aria-label="Graph view">
              {(["2d", "3d"] as const).map((v) => (
                <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
                  className={`inline-flex items-center gap-1 rounded-lg px-3 py-1 font-medium transition-colors ${
                    view === v ? "bg-white text-ink shadow-sm" : "text-slate-500 hover:text-ink"}`}>
                  {v === "3d" ? <Box className="h-3.5 w-3.5" aria-hidden /> : <Network className="h-3.5 w-3.5" aria-hidden />}
                  {v.toUpperCase()}
                </button>
              ))}
            </div>
          }>
            <div className="grid gap-3 md:grid-cols-[1fr_auto]">
              <div className="relative">
                <Field id="gsearch" label="Find a node (supplier, SKU, PO, SO, invoice…)" value={q}
                  placeholder="e.g. SUP-03, SKU-A, PO-00015" onChange={(e) => setQ(e.target.value)} />
                {hits.length > 0 && (
                  <ul className="absolute z-10 mt-1 max-h-64 w-full overflow-auto rounded-xl border border-line bg-white shadow-lg">
                    {hits.map((h) => (
                      <li key={h.id}>
                        <button className="w-full px-3 py-1.5 text-left text-sm hover:bg-brand-50"
                          onClick={() => { setCenter(h.id); setQ(""); setHits([]); }}>
                          <span className="font-medium">{h.id}</span>{" "}
                          {h.label && h.label !== h.key && <span className="text-slate-500">{h.label}</span>}
                          {h.missing && <Badge tone="red">missing</Badge>}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <Select id="depth" label="Neighbourhood depth" value={String(depth)} onChange={(e) => setDepth(Number(e.target.value))}>
                <option value="1">1 hop</option>
                <option value="2">2 hops</option>
              </Select>
            </div>
            {!center && <p className="mt-3 text-sm text-slate-500">Search for a node, or pick a missing reference above.</p>}
            {center && nb && option && (
              <div className="mt-4">
                <p className="mb-1 text-sm">
                  Centre: <span className="font-medium">{center}</span>
                  {nb.truncated && <span className="text-amber-700"> · showing the first {nb.nodes.length} nodes</span>}
                  <span className="text-slate-500"> · click a node to re-centre</span>
                </p>
                {view === "2d" ? (
                  <EChart option={option} height={460} ariaLabel={`Graph neighbourhood of ${center}`}
                    onNodeClick={(name) => { if (name.includes(":")) setCenter(name); }} />
                ) : (
                  <Graph3D nodes={nb.nodes} edges={nb.edges} centre={nb.center} colors={TYPE_COLORS} height={460}
                    ariaLabel={`3D graph neighbourhood of ${center}`} onNodeClick={(id) => setCenter(id)} />
                )}
                <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-500">
                  {TYPES.filter((t) => nb.nodes.some((n) => n.type === t)).map((t) => (
                    <span key={t} className="inline-flex items-center gap-1">
                      <span className="h-2.5 w-2.5 rounded-full" style={{ background: TYPE_COLORS[t] }} />{t.replaceAll("_", " ")}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </Card>

          {center && (
            <Card title={`Impact trace from ${center}`} icon={Radar} actions={
              <div className="flex items-end gap-2">
                <Select id="idepth" aria-label="Impact depth" value={String(impactDepth)} onChange={(e) => setImpactDepth(Number(e.target.value))}>
                  {[1, 2, 3, 4, 5, 6].map((d) => <option key={d} value={d}>{d} hops downstream</option>)}
                </Select>
                <Button onClick={runImpact}>Trace impact</Button>
              </div>
            }>
              {!impact ? (
                <p className="text-sm text-slate-500">Follows edges downstream to list every object that depends on this one.</p>
              ) : (
                <div className="space-y-3">
                  <p className="text-sm">
                    <span className="font-semibold">{impact.reached}</span> downstream objects within {impact.max_depth} hops.
                    Open payables reached: <span className="font-semibold">{fmtMoney(impact.exposure.open_payables)}</span>;
                    open receivables reached: <span className="font-semibold">{fmtMoney(impact.exposure.open_receivables)}</span>.
                  </p>
                  {impact.affected_products.length > 0 && (
                    <p className="text-sm">Products affected: {impact.affected_products.join(", ")}</p>
                  )}
                  <Table head={["Object type", "Count", "Examples"]}>
                    {Object.entries(impact.by_type).map(([t, v]) => (
                      <tr key={t}>
                        <Td>{t.replaceAll("_", " ")}</Td><Td>{v.count}</Td>
                        <td className="px-3 py-1.5 text-xs text-slate-600">
                          {v.examples.map((x) => (
                            <button key={x} className="mr-2 underline" onClick={() => setCenter(x)}>{x.split(":")[1]}</button>
                          ))}
                        </td>
                      </tr>
                    ))}
                  </Table>
                  <p className="text-xs text-slate-500">
                    Exposure sums the unpaid balance of invoices reached by the trace. It shows what is connected, not
                    a forecast of loss.
                  </p>
                </div>
              )}
            </Card>
          )}
        </>
      )}
    </div>
  );
}
