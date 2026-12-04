"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Pager, StatusBadge, Table, Td, cell } from "@/components/data";
import { Database, Sparkles, Table2, Upload } from "lucide-react";
import { Accent } from "@/components/brand";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Spinner } from "@/components/ui";
import { ApiError, errorMessage, type Dataset, type Job, type Page, type Template } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";

interface DemoEntry {
  kind: string;
  dataset: string;
  version?: number;
  accepted?: number;
  rejected?: number;
  warnings?: number;
  skipped?: string;
}

export default function DataHubPage() {
  const { api, can, currentOrg } = useAuth();
  const canUpload = can("data:upload");
  const router = useRouter();

  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [kind, setKind] = useState("suppliers");
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState(""); // "" = new dataset, else dataset id
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<{ msg: string; versionId?: string } | null>(null);

  const [demoJob, setDemoJob] = useState<Job | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [resetMsg, setResetMsg] = useState<string | null>(null);
  const canReset = can("settings:manage");

  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [entity, setEntity] = useState<string | null>(null);
  const [rows, setRows] = useState<Page<Record<string, unknown>> | null>(null);

  const loadCounts = useCallback(() => api.entityCounts().then(setCounts), [api]);

  useEffect(() => {
    Promise.all([api.templates(), api.datasets(200, 0), api.entityCounts()])
      .then(([t, d, c]) => {
        setTemplates(t);
        setDatasets(d.items);
        setCounts(c);
      })
      .catch((e) => setError(errorMessage(e)));
  }, [api]);

  const template = useMemo(() => templates?.find((t) => t.kind === kind) ?? null, [templates, kind]);
  const sameKind = datasets.filter((d) => d.kind === kind);

  async function downloadTemplate() {
    try {
      const text = await api.templateCsv(kind);
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `${kind}_template.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setUploading(true);
    setUploadError(null);
    try {
      const d = await api.upload({
        file, filename: file.name, kind,
        datasetId: target || undefined,
        datasetName: target ? undefined : name || undefined,
        description: description || undefined,
      });
      router.push(`/app/datasets/versions/${d.version.id}`);
    } catch (err) {
      const versionId = err instanceof ApiError && err.code === "duplicate_upload"
        ? (err.details as { version_id?: string } | undefined)?.version_id : undefined;
      setUploadError({ msg: errorMessage(err), versionId });
      setUploading(false);
    }
  }

  async function loadDemo() {
    setDemoError(null);
    try {
      const first = await api.loadDemo();
      const done = await waitForJob(api.job, first, setDemoJob);
      if (done.status === "failed") setDemoError(done.error ?? "Demo load failed");
      await loadCounts();
      setDatasets((await api.datasets(200, 0)).items);
    } catch (e) {
      setDemoError(errorMessage(e));
    }
  }

  async function resetDemo() {
    if (!window.confirm("Permanently delete all SYNTHETIC datasets, records and reconciliation runs in this organization? Your own (non-synthetic) data is not touched. This cannot be undone.")) return;
    setDemoError(null);
    try {
      const r = await api.resetDemo();
      setDemoJob(null);
      setResetMsg(`Removed ${r.removed.datasets ?? 0} synthetic datasets and ${r.removed.reconciliation_runs ?? 0} reconciliation runs.`);
      await loadCounts();
      setDatasets((await api.datasets(200, 0)).items);
      setRows(null);
      setEntity(null);
    } catch (e) {
      setDemoError(errorMessage(e));
    }
  }

  async function openEntity(name: string, offset = 0) {
    setEntity(name);
    try {
      setRows(await api.entityRows(name, 25, offset));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const demoRunning = demoJob !== null && (demoJob.status === "queued" || demoJob.status === "running");
  const demoResult = demoJob?.status === "succeeded" ? (demoJob.result?.datasets as DemoEntry[] | undefined) : undefined;

  return (
    <div className="max-w-6xl space-y-6">
      <PageHeader
        eyebrow={<Badge tone="slate"><Database className="h-3 w-3" aria-hidden /> Business state</Badge>}
        title={<>Business data <Accent>hub</Accent></>}
        subtitle="Import P2P and O2C records as CSV or XLSX. Each upload is a new version: source rows kept as received, mapped, validated row by row, and only accepted rows committed."
      />

      {error && <Alert>{error}</Alert>}
      {!canUpload && <Alert kind="info">Your role can view data but not upload or commit it.</Alert>}

      <Card title="Synthetic demo company: ABC Retail" icon={Sparkles}>
        <p className="text-sm text-slate-700">
          Loads 12 generated files for a fictional Indian FMCG retailer/wholesaler (Sep–Nov 2026, INR) through the same
          upload, validation and commit pipeline as your own data. The data is <strong>synthetic</strong> and every
          record is flagged as such. It contains deliberately injected problems (a supplier with undisclosed lead time
          and terms, a goods receipt for an unknown PO, a duplicate payment and an invoice price variance) so the
          evidence checks in later phases have something real to find.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button onClick={loadDemo} disabled={!canUpload || demoRunning || currentOrg === null}>
            {demoRunning ? "Loading…" : "Load ABC Retail demo"}
          </Button>
          {demoJob && <StatusBadge status={demoJob.status} />}
          {demoRunning && <span className="text-sm text-slate-600">{demoJob.progress}%</span>}
          {canReset && (
            <Button variant="danger" onClick={resetDemo} disabled={demoRunning}>Remove synthetic demo data</Button>
          )}
        </div>
        {resetMsg && <div className="mt-3"><Alert kind="success">{resetMsg}</Alert></div>}
        {demoError && <div className="mt-3"><Alert>{demoError}</Alert></div>}
        {demoResult && (
          <div className="mt-4">
            <Table head={["Template", "Dataset", "Version", "Accepted", "Rejected", "Warnings"]}>
              {demoResult.map((d) => (
                <tr key={d.kind}>
                  <Td>{d.kind}</Td>
                  <Td>{d.dataset}</Td>
                  {d.skipped ? (
                    <td colSpan={4} className="px-3 py-1.5 text-slate-500">Skipped: {d.skipped}</td>
                  ) : (
                    <>
                      <Td>{d.version}</Td>
                      <Td>{d.accepted}</Td>
                      <Td className={d.rejected ? "text-red-700" : ""}>{d.rejected}</Td>
                      <Td className={d.warnings ? "text-amber-700" : ""}>{d.warnings}</Td>
                    </>
                  )}
                </tr>
              ))}
            </Table>
            <p className="mt-2 text-sm">
              <Link className="text-brand-700 underline" href="/app/datasets">Open the Dataset Catalogue</Link> to see
              each version&apos;s rejected rows, warnings, profile and lineage.
            </p>
          </div>
        )}
      </Card>

      <Card title="Upload a file" icon={Upload}>
        {!templates ? <Spinner /> : (
          <form onSubmit={upload} className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              <Select id="kind" label="Template" value={kind} onChange={(e) => { setKind(e.target.value); setTarget(""); }}>
                {templates.map((t) => <option key={t.kind} value={t.kind}>{t.label} ({t.process})</option>)}
              </Select>
              <div className="space-y-1">
                <label htmlFor="file" className="block text-sm font-medium text-slate-700">File (.csv or .xlsx)</label>
                <input id="file" type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="block w-full text-sm file:mr-3 file:rounded-xl file:border file:border-line file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium hover:file:bg-brand-50" />
              </div>
              <Select id="target" label="Dataset" value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">New dataset</option>
                {sameKind.map((d) => (
                  <option key={d.id} value={d.id}>New version of “{d.name}” (v{d.version_count + 1})</option>
                ))}
              </Select>
              {!target && (
                <Field id="dsname" label="Dataset name (optional)" value={name} maxLength={200}
                  placeholder={template ? `${template.label} – ${file?.name ?? "file name"}` : ""}
                  onChange={(e) => setName(e.target.value)} />
              )}
              <Field id="desc" label="Description (optional)" value={description} maxLength={1000}
                onChange={(e) => setDescription(e.target.value)} />
            </div>
            {uploadError && (
              <Alert>
                {uploadError.msg}
                {uploadError.versionId && (
                  <> <Link className="underline" href={`/app/datasets/versions/${uploadError.versionId}`}>Open the existing version</Link>.</>
                )}
              </Alert>
            )}
            <div className="flex gap-3">
              <Button type="submit" disabled={!canUpload || !file || uploading}>{uploading ? "Uploading…" : "Upload and validate"}</Button>
              <Button type="button" variant="secondary" onClick={downloadTemplate}>Download {kind} template</Button>
            </div>
          </form>
        )}
        {template && (
          <div className="mt-5 space-y-2">
            <p className="text-sm text-slate-700">
              <Badge tone="brand">{template.process}</Badge> {template.description}
            </p>
            <p className="text-xs text-slate-500">
              Business key: <code>{template.key.join(" + ")}</code>
              {template.references.length > 0 && (
                <> · References: {template.references.map((r) => `${r.field} → ${r.entity}.${r.entity_field}`).join(", ")}</>
              )}
            </p>
            <Table head={["Field", "Type", "Required", "Rules", "Meaning"]}>
              {template.fields.map((f) => (
                <tr key={f.name}>
                  <Td><code>{f.name}</code></Td>
                  <Td>{f.type}</Td>
                  <Td>{f.required ? "yes" : ""}</Td>
                  <Td>
                    {[f.min !== null ? `≥ ${f.min}` : "", f.max !== null ? `≤ ${f.max}` : "",
                      f.choices.length ? f.choices.join(" | ") : ""].filter(Boolean).join(", ")}
                  </Td>
                  <td className="px-3 py-1.5 text-slate-600">{f.description}</td>
                </tr>
              ))}
            </Table>
          </div>
        )}
      </Card>

      <Card title="Committed business records" icon={Table2} actions={<Button variant="secondary" onClick={() => loadCounts()}>Refresh</Button>}>
        <p className="mb-3 text-sm text-slate-600">
          Records committed from accepted rows, one table per business object. Each record keeps a link to the dataset
          version and source row it came from. Values are shown as stored; nothing here is computed or reconciled yet
          (reconciliation is Phase 3).
        </p>
        {!counts ? <Spinner /> : (
          <div className="flex flex-wrap gap-2">
            {Object.entries(counts).map(([k, n]) => (
              <button key={k} onClick={() => openEntity(k)}
                className={`rounded-full border px-3 py-1.5 text-sm transition-colors ${entity === k ? "border-brand-300 bg-brand-50 font-medium text-brand-800" : "border-line bg-white hover:bg-slate-50"}`}>
                {k.replaceAll("_", " ")} <span className="font-semibold">{n}</span>
              </button>
            ))}
          </div>
        )}
        {entity && rows && (
          <div className="mt-4">
            <EntityTable rows={rows.items} />
            <Pager page={rows} onPage={(o) => openEntity(entity, o)} />
          </div>
        )}
      </Card>
    </div>
  );
}

function EntityTable({ rows }: { rows: Record<string, unknown>[] }) {
  if (!rows.length) return <Table head={["—"]} empty>{null}</Table>;
  const cols = Object.keys(rows[0]).filter((c) => c !== "id" && c !== "created_at" && c !== "updated_at");
  return (
    <Table head={cols}>
      {rows.map((r) => (
        <tr key={String(r.id)}>
          {cols.map((c) => (
            <Td key={c}>
              {c === "source_version_id" && r[c] ? (
                <Link className="text-brand-700 underline" href={`/app/datasets/versions/${r[c]}`}>version</Link>
              ) : c === "is_synthetic" ? (r[c] ? <Badge tone="amber">synthetic</Badge> : "no") : cell(r[c])}
            </Td>
          ))}
        </tr>
      ))}
    </Table>
  );
}
